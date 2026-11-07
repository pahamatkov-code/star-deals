from sqlalchemy import Column, Integer, String, ForeignKey, DateTime
from sqlalchemy.orm import relationship
from datetime import datetime
from app.models.base import Base

class CartItem(Base):
    __tablename__ = "cart_items"
    id = Column(Integer, primary_key=True)
    user_id = Column(String(255), nullable=False)
    deal_id = Column(Integer, ForeignKey("deals.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    deal = relationship("Deal")