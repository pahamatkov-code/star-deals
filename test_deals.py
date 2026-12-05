import asyncio
from datetime import datetime
from sqlalchemy.future import select
from app.database import async_session
from app.models import Deal

async def test():
    async with async_session() as session:
        # Всі акції
        result = await session.execute(select(Deal))
        all_deals = result.scalars().all()
        print(f"Всього акцій: {len(all_deals)}")
        for d in all_deals:
            print(f"ID: {d.id}, expires_at: {d.expires_at}, status: {d.status}")

        # Активні (з фільтром)
        now = datetime.utcnow()
        result = await session.execute(
            select(Deal).where(Deal.expires_at >= now)
        )
        active_deals = result.scalars().all()
        print(f"\nАктивних акцій (>= {now}): {len(active_deals)}")
        for d in active_deals:
            print(f"ID: {d.id}, expires_at: {d.expires_at}, status: {d.status}")

asyncio.run(test())