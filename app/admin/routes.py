
import logging
import os
import secrets
from datetime import datetime, timedelta

from dotenv import load_dotenv
from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates
from sqlalchemy import delete, select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from telegram import Bot
from telegram.error import TelegramError

from app.database import get_db
from app.models import (
    Product, Deal, Store, DealStatus, CartItem,
    Order, OrderItem, OrderStatus, Subscriber,
)

load_dotenv()
logger = logging.getLogger("star_deals.admin")

templates = Jinja2Templates(directory="app/admin/templates")
security = HTTPBasic(auto_error=False)
STORE_NAME = "Авілона"


# ---------------------------------------------------------------------------
# АВТОРИЗАЦІЯ АДМІНІСТРАТОРА
# ---------------------------------------------------------------------------

async def require_admin(
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> str:
    """Захищає всі маршрути цього router через HTTP Basic Auth."""
    expected_username = os.getenv("ADMIN_USERNAME")
    expected_password = os.getenv("ADMIN_PASSWORD")

    # Fail closed: без налаштованих секретів адмінка недоступна.
    if not expected_username or not expected_password:
        logger.error(
            "Адмін-доступ вимкнено: ADMIN_USERNAME або ADMIN_PASSWORD не задані"
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Адміністративний доступ не налаштований",
        )

    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Потрібна авторизація",
            headers={"WWW-Authenticate": "Basic"},
        )

    username_ok = secrets.compare_digest(
        credentials.username.encode("utf-8"),
        expected_username.encode("utf-8"),
    )
    password_ok = secrets.compare_digest(
        credentials.password.encode("utf-8"),
        expected_password.encode("utf-8"),
    )

    if not (username_ok and password_ok):
        logger.warning(
            "Невдала спроба входу в адмінку з логіном %r",
            credentials.username[:80],
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неправильний логін або пароль",
            headers={"WWW-Authenticate": "Basic"},
        )

    return credentials.username


# Усі маршрути адмінки, GET і POST, захищені однією залежністю.
router = APIRouter(dependencies=[Depends(require_admin)])


# ---------------------------------------------------------------------------
# ДОЗВОЛЕНІ ПЕРЕХОДИ СТАТУСІВ
# ---------------------------------------------------------------------------

ALLOWED_STATUS_TRANSITIONS = {
    OrderStatus.pending: {OrderStatus.confirmed, OrderStatus.cancelled},
    OrderStatus.confirmed: {OrderStatus.preparing, OrderStatus.cancelled},
    OrderStatus.preparing: {OrderStatus.completed, OrderStatus.cancelled},
    OrderStatus.completed: set(),
    OrderStatus.cancelled: set(),
}

STATUS_MESSAGES = {
    OrderStatus.confirmed: (
        "✅ Ваше замовлення №{order_id} підтверджено! "
        "Ми прийняли його в обробку."
    ),
    OrderStatus.preparing: (
        "📦 Замовлення №{order_id} вже готується. "
        "Ми повідомимо вас про подальші зміни."
    ),
    OrderStatus.completed: (
        "🎉 Замовлення №{order_id} виконано! Дякуємо, що обрали нас."
    ),
    OrderStatus.cancelled: (
        "❌ Замовлення №{order_id} скасовано. "
        "Якщо маєте запитання, зв'яжіться з менеджером."
    ),
}


# ---------------------------------------------------------------------------
# TELEGRAM: СПОВІЩЕННЯ ПОКУПЦЯ
# ---------------------------------------------------------------------------

async def notify_customer(
    order_id: int,
    telegram_user_id: str | None,
    new_status: OrderStatus,
) -> bool:
    """Надсилає повідомлення після успішного commit статусу."""
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    message_template = STATUS_MESSAGES.get(new_status)

    if not telegram_user_id:
        logger.info("У замовлення №%s немає Telegram ID покупця", order_id)
        return False
    if not token:
        logger.error("TELEGRAM_BOT_TOKEN не заданий; сповіщення не надіслано")
        return False
    if not message_template:
        logger.warning("Немає шаблону повідомлення для статусу %s", new_status)
        return False

    bot = Bot(token=token)
    try:
        await bot.initialize()
        await bot.send_message(
            chat_id=telegram_user_id,
            text=message_template.format(order_id=order_id),
        )
        logger.info("Покупця сповіщено про замовлення №%s", order_id)
        return True
    except TelegramError:
        logger.exception(
            "Telegram не доставив повідомлення для замовлення №%s",
            order_id,
        )
        return False
    except Exception:
        logger.exception(
            "Помилка сповіщення покупця для замовлення №%s",
            order_id,
        )
        return False
    finally:
        try:
            await bot.shutdown()
        except Exception:
            logger.debug(
                "Помилка закриття Telegram Bot session",
                exc_info=True,
            )


# ---------------------------------------------------------------------------
# СТОРІНКА АКЦІЙ
# ---------------------------------------------------------------------------

@router.get("/admin", response_class=HTMLResponse)
async def admin_page(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Deal)
        .options(selectinload(Deal.product))
        .order_by(Deal.created_at.desc())
    )
    return templates.TemplateResponse(
        request=request,
        name="admin.html",
        context={"deals": result.scalars().all()},
    )


# ---------------------------------------------------------------------------
# ДОДАВАННЯ АКЦІЇ
# ---------------------------------------------------------------------------

@router.post("/admin/add_deal")
async def add_deal(
    title: str = Form(...),
    old_price: float = Form(...),
    new_price: float = Form(...),
    days_valid: int = Form(...),
    image_url: str = Form(""),
    category: str = Form("Інше"),
    db: AsyncSession = Depends(get_db),
):
    title = title.strip()
    category = category.strip() or "Інше"
    image_url = image_url.strip() or None

    if not title:
        raise HTTPException(
            status_code=400,
            detail="Назва товару обов'язкова",
        )
    if old_price <= 0 or new_price <= 0:
        raise HTTPException(
            status_code=400,
            detail="Ціни мають бути більшими за нуль",
        )
    if new_price > old_price:
        raise HTTPException(
            status_code=400,
            detail="Акційна ціна не може бути більшою за звичайну",
        )
    if not 1 <= days_valid <= 365:
        raise HTTPException(
            status_code=400,
            detail="Термін дії акції має бути від 1 до 365 днів",
        )

    try:
        product_result = await db.execute(
            select(Product).where(Product.name == title)
        )
        product = product_result.scalars().first()

        if product is None:
            store_result = await db.execute(
                select(Store).where(Store.name == STORE_NAME)
            )
            store = store_result.scalars().first()

            if store is None:
                store = Store(name=STORE_NAME)
                db.add(store)
                await db.flush()

            product = Product(
                name=title,
                store_id=store.id,
                category=category,
            )
            db.add(product)
            await db.flush()
        else:
            product.category = category

        db.add(Deal(
            product_id=product.id,
            old_price=old_price,
            new_price=new_price,
            image_url=image_url,
            expires_at=datetime.utcnow() + timedelta(days=days_valid),
            status=DealStatus.published,
        ))
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("Не вдалося створити акцію для товару %s", title)
        raise

    return RedirectResponse(url="/admin", status_code=303)


# ---------------------------------------------------------------------------
# ВИДАЛЕННЯ АКЦІЇ
# ---------------------------------------------------------------------------

@router.post("/admin/delete_deal/{deal_id}")
async def delete_deal(
    deal_id: int,
    db: AsyncSession = Depends(get_db),
):
    try:
        deal = await db.get(Deal, deal_id)
        if deal is not None:
            await db.execute(
                delete(CartItem).where(CartItem.deal_id == deal_id)
            )
            await db.delete(deal)
            await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("Не вдалося видалити акцію id=%s", deal_id)
        raise

    return RedirectResponse(url="/admin", status_code=303)


# ---------------------------------------------------------------------------
# СПИСОК ЗАМОВЛЕНЬ
# ---------------------------------------------------------------------------

@router.get("/admin/orders", response_class=HTMLResponse)
async def admin_orders(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Order)
        .options(selectinload(Order.items))
        .order_by(Order.created_at.desc())
    )
    return templates.TemplateResponse(
        request=request,
        name="orders.html",
        context={"orders": result.scalars().all()},
    )


# ---------------------------------------------------------------------------
# ДЕТАЛІ ЗАМОВЛЕННЯ
# ---------------------------------------------------------------------------

@router.get("/admin/orders/{order_id}", response_class=HTMLResponse)
async def admin_order_detail(
    order_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == order_id)
    )
    order = result.scalars().first()

    if order is None:
        return RedirectResponse(
            url="/admin/orders",
            status_code=303,
        )

    return templates.TemplateResponse(
        request=request,
        name="order_detail.html",
        context={"order": order},
    )


# ---------------------------------------------------------------------------
# ЗМІНА СТАТУСУ + TELEGRAM-СПОВІЩЕННЯ
# ---------------------------------------------------------------------------

@router.post("/admin/orders/{order_id}/status/{status}")
async def change_order_status(
    order_id: int,
    status: str,
    db: AsyncSession = Depends(get_db),
):
    order = await db.get(Order, order_id)
    if order is None:
        return RedirectResponse(
            url="/admin/orders",
            status_code=303,
        )

    try:
        new_status = OrderStatus(status)
    except ValueError:
        logger.warning(
            "Невідомий статус %r для замовлення №%s",
            status,
            order_id,
        )
        return RedirectResponse(
            url=f"/admin/orders/{order_id}",
            status_code=303,
        )

    allowed = ALLOWED_STATUS_TRANSITIONS.get(order.status, set())
    if new_status not in allowed:
        logger.info(
            "Заборонений перехід статусу для замовлення №%s",
            order_id,
        )
        return RedirectResponse(
            url=f"/admin/orders/{order_id}",
            status_code=303,
        )

    telegram_user_id = order.telegram_user_id
    try:
        order.status = new_status
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception(
            "Не вдалося змінити статус замовлення №%s",
            order_id,
        )
        raise

    # Telegram викликається після commit. Його збій не відкочує статус у БД.
    await notify_customer(order_id, telegram_user_id, new_status)

    return RedirectResponse(
        url=f"/admin/orders/{order_id}",
        status_code=303,
    )


# ---------------------------------------------------------------------------
# ВИДАЛЕННЯ ЗАМОВЛЕННЯ
# ---------------------------------------------------------------------------

@router.post("/admin/orders/{order_id}/delete")
async def delete_order(
    order_id: int,
    db: AsyncSession = Depends(get_db),
):
    try:
        order = await db.get(Order, order_id)
        if order is not None:
            await db.execute(
                delete(OrderItem).where(OrderItem.order_id == order_id)
            )
            await db.delete(order)
            await db.commit()
    except Exception:
        await db.rollback()
        logger.exception(
            "Не вдалося видалити замовлення №%s",
            order_id,
        )
        raise

    return RedirectResponse(
        url="/admin/orders",
        status_code=303,
    )


# ---------------------------------------------------------------------------
# ПІДПИСНИКИ
# ---------------------------------------------------------------------------

@router.get("/admin/subscribers", response_class=HTMLResponse)
async def subscribers_page(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    total_subscribers = await db.scalar(
        select(func.count()).select_from(Subscriber)
    )

    active_subscribers = await db.scalar(
        select(func.count())
        .select_from(Subscriber)
        .where(Subscriber.is_active.is_(True))
    )

    return templates.TemplateResponse(
        request=request,
        name="subscribers.html",
        context={
            "total_subscribers": total_subscribers or 0,
            "active_subscribers": active_subscribers or 0,
        },
    )
