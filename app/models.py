from datetime import datetime, date
from sqlalchemy import String, Float, Boolean, Date, DateTime, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base


class Source(Base):
    """Origen de ofertas: un catálogo (PDF/URL de folleto) o una web."""
    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    store: Mapped[str] = mapped_column(String(100))      # Ej: Carrefour
    kind: Mapped[str] = mapped_column(String(20))        # "catalog" | "web"
    url: Mapped[str] = mapped_column(String(500))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_checked: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_status: Mapped[str] = mapped_column(String(20), default="never")  # never|queued|running|ok|unchanged|error
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    offers: Mapped[list["Offer"]] = relationship(
        back_populates="source", cascade="all, delete-orphan"
    )

    @property
    def offers_count(self) -> int:
        return len(self.offers)


class Offer(Base):
    """Una oferta concreta extraída de un catálogo o web."""
    __tablename__ = "offers"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    store: Mapped[str] = mapped_column(String(100))
    product_name: Mapped[str] = mapped_column(String(200))
    product_key: Mapped[str] = mapped_column(String(250), index=True)  # nombre normalizado para buscar
    brand: Mapped[str | None] = mapped_column(String(100), nullable=True)
    category: Mapped[str | None] = mapped_column(String(60), nullable=True)
    price: Mapped[float] = mapped_column(Float)
    original_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    offer_note: Mapped[str | None] = mapped_column(String(200), nullable=True)  # "2ª unidad al 50%"
    quantity_value: Mapped[float | None] = mapped_column(Float, nullable=True)  # cantidad total del envase/pack
    quantity_unit: Mapped[str | None] = mapped_column(String(10), nullable=True)  # g, kg, ml, l, ud
    unit_price: Mapped[float | None] = mapped_column(Float, nullable=True)        # €/kg, €/l o €/ud
    unit_label: Mapped[str | None] = mapped_column(String(10), nullable=True)     # "kg", "l", "ud"
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    source: Mapped[Source] = relationship(back_populates="offers")


class Habitual(Base):
    """Producto que te interesa ('interested') o que descartas siempre ('discarded')."""
    __tablename__ = "habituals"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    product_key: Mapped[str] = mapped_column(String(250), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="interested")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ShoppingItem(Base):
    """Un artículo de la lista de la compra."""
    __tablename__ = "shopping_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    product_key: Mapped[str] = mapped_column(String(250), index=True)
    quantity: Mapped[float] = mapped_column(Float, default=1)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    checked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
