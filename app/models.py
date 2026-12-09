from datetime import datetime, date
from sqlalchemy import String, Float, Boolean, Date, DateTime, ForeignKey, Text, Integer, LargeBinary
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base


class Center(Base):
    """Supermercado / centro de tu zona. Solo se muestran ofertas de los centros marcados."""
    __tablename__ = "centers"

    id: Mapped[int] = mapped_column(primary_key=True)
    chain: Mapped[str] = mapped_column(String(100))                 # Carrefour
    name: Mapped[str] = mapped_column(String(150))                  # Carrefour Alcalá
    locality: Mapped[str | None] = mapped_column(String(100), nullable=True)
    selected: Mapped[bool | None] = mapped_column(Boolean, default=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    sources: Mapped[list["Source"]] = relationship(back_populates="center")


class Source(Base):
    """Origen de ofertas: catalog (URL de un folleto), index (página que lista los folletos de la cadena),
    web (página de ofertas) o search (buscador de la web con {q})."""
    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    store: Mapped[str] = mapped_column(String(100))      # cadena, ej: Carrefour
    kind: Mapped[str] = mapped_column(String(20))        # "catalog" | "index" | "web" | "search"
    url: Mapped[str] = mapped_column(String(500))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    center_id: Mapped[int | None] = mapped_column(ForeignKey("centers.id"), nullable=True)
    last_checked: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_status: Mapped[str] = mapped_column(String(20), default="never")  # never|queued|running|ok|unchanged|expired|error
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    center: Mapped[Center | None] = relationship(back_populates="sources")
    offers: Mapped[list["Offer"]] = relationship(back_populates="source", cascade="all, delete-orphan")
    catalogs: Mapped[list["Catalog"]] = relationship(back_populates="source", cascade="all, delete-orphan")

    @property
    def offers_count(self) -> int:
        return len(self.offers)


class Catalog(Base):
    """Historial de folletos tratados. Un folleto ya tratado no se vuelve a pasar por la IA.

    status: active (sus ofertas se muestran) | replaced (la fuente ya publica otro; se ocultan)
            | expired (caducado; ofertas borradas, queda el registro)
            | ignored (no es un folleto útil; no se vuelve a analizar y sus ofertas se ocultan).
    """
    __tablename__ = "catalogs"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    center_id: Mapped[int | None] = mapped_column(ForeignKey("centers.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(500))
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    pages: Mapped[int] = mapped_column(Integer, default=0)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)          # hash de las imágenes
    fingerprint: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)  # huella estable
    status: Mapped[str | None] = mapped_column(String(20), default="active", nullable=True)
    offers_found: Mapped[int | None] = mapped_column(Integer, nullable=True)
    times_seen: Mapped[int | None] = mapped_column(Integer, default=1, nullable=True)
    failed_pages: Mapped[str | None] = mapped_column(String(200), nullable=True)  # "3,7": se reintentan solo esas
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    source: Mapped[Source] = relationship(back_populates="catalogs")
    offers: Mapped[list["Offer"]] = relationship(back_populates="catalog", cascade="all, delete-orphan")


class Offer(Base):
    """Una oferta concreta extraída de un catálogo o web."""
    __tablename__ = "offers"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    catalog_id: Mapped[int | None] = mapped_column(ForeignKey("catalogs.id"), nullable=True)
    center_id: Mapped[int | None] = mapped_column(ForeignKey("centers.id"), nullable=True)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)              # hoja del folleto
    store: Mapped[str] = mapped_column(String(100))
    product_name: Mapped[str] = mapped_column(String(200))
    product_key: Mapped[str] = mapped_column(String(250), index=True)  # nombre normalizado para buscar
    generic_name: Mapped[str | None] = mapped_column(String(120), nullable=True)  # "leche entera"
    group_key: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    brand: Mapped[str | None] = mapped_column(String(100), nullable=True)
    category: Mapped[str | None] = mapped_column(String(60), nullable=True)
    price: Mapped[float] = mapped_column(Float)                                     # 1 unidad, sin promo multiunidad
    original_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    offer_note: Mapped[str | None] = mapped_column(String(200), nullable=True)      # "2ª unidad al 50%"
    promo_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    promo_buy: Mapped[int | None] = mapped_column(Integer, nullable=True)           # unidades a comprar
    promo_pay_total: Mapped[float | None] = mapped_column(Float, nullable=True)     # pagas por esas unidades
    effective_price: Mapped[float | None] = mapped_column(Float, nullable=True)     # €/unidad con promo
    effective_unit_price: Mapped[float | None] = mapped_column(Float, nullable=True)  # €/kg, €/l con promo
    quantity_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    quantity_unit: Mapped[str | None] = mapped_column(String(10), nullable=True)
    unit_price: Mapped[float | None] = mapped_column(Float, nullable=True)          # €/kg, €/l o €/ud sin promo
    unit_label: Mapped[str | None] = mapped_column(String(10), nullable=True)
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    has_thumb: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    thumb: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    source: Mapped[Source] = relationship(back_populates="offers")
    catalog: Mapped[Catalog | None] = relationship(back_populates="offers")
    center: Mapped[Center | None] = relationship()


class Habitual(Base):
    """Producto que te interesa ('interested') o que descartas siempre ('discarded')."""
    __tablename__ = "habituals"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    product_key: Mapped[str] = mapped_column(String(250), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="interested")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ShoppingItem(Base):
    """Mi lista: cosas pendientes de comprar (no urgentes)."""
    __tablename__ = "shopping_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    product_key: Mapped[str] = mapped_column(String(250), index=True)
    group_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    quantity: Mapped[float] = mapped_column(Float, default=1)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    checked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BasketItem(Base):
    """Cesta: lo que vas a comprar ahora (ofertas elegidas o copias de Mi lista)."""
    __tablename__ = "basket_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    product_key: Mapped[str] = mapped_column(String(250), index=True)
    group_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    quantity: Mapped[float] = mapped_column(Float, default=1)
    offer_id: Mapped[int | None] = mapped_column(Integer, nullable=True)          # oferta elegida (si viene de Ofertas)
    shopping_item_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # si es copia de Mi lista
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Purchase(Base):
    """Compra hecha desde la Cesta (historial para 'Añadir últimas compras')."""
    __tablename__ = "purchases"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    center_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    center_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    total: Mapped[float | None] = mapped_column(Float, nullable=True)

    items: Mapped[list["PurchaseItem"]] = relationship(
        back_populates="purchase", cascade="all, delete-orphan", order_by="PurchaseItem.id"
    )


class PurchaseItem(Base):
    __tablename__ = "purchase_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    purchase_id: Mapped[int] = mapped_column(ForeignKey("purchases.id"))
    name: Mapped[str] = mapped_column(String(200))
    product_key: Mapped[str] = mapped_column(String(250))
    group_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    quantity: Mapped[float] = mapped_column(Float, default=1)
    cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    product_name: Mapped[str | None] = mapped_column(String(200), nullable=True)  # producto concreto comprado

    purchase: Mapped[Purchase] = relationship(back_populates="items")


class PendingUpload(Base):
    """PDF subido desde el ordenador, esperando a que GitHub Actions lo analice. Se borra al terminar."""
    __tablename__ = "pending_uploads"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(Integer)
    filename: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(200))
    fingerprint: Mapped[str | None] = mapped_column(String(80), nullable=True)
    pdf: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
