from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import delete
from sqlalchemy.orm import selectinload
from app.database import get_db
from app.models import Product, Deal, Store, DealStatus, CartItem, Order
from datetime import datetime, timedelta

router = APIRouter()
templates = Jinja2Templates(directory="app/admin/templates")

# ================= СТОРІНКА АКЦІЙ =================
@router.get("/admin", response_class=HTMLResponse)
async def admin_page(request: Request, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Deal)
        .options(selectinload(Deal.product))
        .order_by(Deal.created_at.desc())
    )
    deals = result.scalars().all()
    return templates.TemplateResponse(request=request, name="admin.html", context={"deals": deals})

@router.post("/admin/add_deal")
async def add_deal(
    title: str = Form(...),
    old_price: float = Form(...),
    new_price: float = Form(...),
    days_valid: int = Form(...),
    image_url: str = Form(None),
    category: str = Form("Інше"),
    db: AsyncSession = Depends(get_db)
):
    existing_product = await db.execute(
        select(Product).where(Product.name == title)
    )
    product = existing_product.scalars().first()

    if not product:
        store = Store(name="Авілона")
        db.add(store)
        await db.flush()

        product = Product(name=title, store_id=store.id, category=category)
        db.add(product)
        await db.flush()
    else:
        product.category = category

    deal = Deal(
        product_id=product.id,
        old_price=old_price,
        new_price=new_price,
        image_url=image_url,
        expires_at=datetime.utcnow() + timedelta(days=days_valid),
        status=DealStatus.published
    )
    db.add(deal)
    await db.commit()
    
    return RedirectResponse(url="/admin", status_code=303)

@router.post("/admin/delete_deal/{deal_id}")
async def delete_deal(deal_id: int, db: AsyncSession = Depends(get_db)):
    await db.execute(delete(CartItem).where(CartItem.deal_id == deal_id))
    await db.execute(delete(Deal).where(Deal.id == deal_id))
    await db.commit()
    return RedirectResponse(url="/admin", status_code=303)

# ================= СТОРІНКА ЗАМОВЛЕНЬ =================
@router.get("/admin/orders", response_class=HTMLResponse)
async def admin_orders(request: Request, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Order).options(selectinload(Order.items)).order_by(Order.created_at.desc())
    )
    orders = result.scalars().all()
    return templates.TemplateResponse(request=request, name="orders.html", context={"orders": orders})