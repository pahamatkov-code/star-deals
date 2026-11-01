from sqlalchemy import Column, Integer, Numeric, DateTime, ForeignKey, Enum, CheckConstraint, String
from sqlalchemy.orm import relationship
from datetime import datetime
import enum
from app.models.base import Base

class DealStatus(str, enum.Enum):
    draft = "draft"
    published = "published"
    expired = "expired"
    withdrawn = "withdrawn"

class Deal(Base):
    __tablename__ = "deals"
    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    old_price = Column(Numeric(12, 2), nullable=False)
    new_price = Column(Numeric(12, 2), nullable=False)
    image_url = Column(String(500), nullable=True) # ДОДАНО ФОТО
    starts_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    status = Column(Enum(DealStatus), default=DealStatus.draft)
    created_at = Column(DateTime, default=datetime.utcnow)

    product = relationship("Product", back_populates="deals")

    __table_args__ = (
        CheckConstraint("new_price < old_price", name="check_new_price_less_than_old"),
        CheckConstraint("expires_at > starts_at", name="check_expires_after_start"),
    )