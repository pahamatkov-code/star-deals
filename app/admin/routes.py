from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.models import Product, Deal, Store, DealStatus
from datetime import datetime, timedelta

router = APIRouter()
templates = Jinja2Templates(directory="app/admin/templates")

@router.get("/admin", response_class=HTMLResponse)
async def admin_page(request: Request):
    return templates.TemplateResponse(request=request, name="admin.html")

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
    # 1. Створюємо магазин
    store = Store(name="Авілона")
    db.add(store)
    await db.flush()

    # 2. Створюємо товар (додаємо категорію)
    product = Product(name=title, store_id=store.id, category=category)
    db.add(product)
    await db.flush()

    # 3. Створюємо акцію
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
    
    return {"status": "ok", "message": f"Акцію '{title}' успішно додано в базу!"}