from datetime import datetime, date
from typing import Literal
from pydantic import BaseModel, ConfigDict

SourceKind = Literal["catalog", "index", "web", "search", "upload"]


# ----------------------------- Centros ------------------------------------

class CenterCreate(BaseModel):
    chain: str
    name: str
    locality: str | None = None
    selected: bool = True


class CenterUpdate(BaseModel):
    chain: str | None = None
    name: str | None = None
    locality: str | None = None
    selected: bool | None = None


class CenterOut(BaseModel):
    id: int
    chain: str
    name: str
    locality: str | None
    selected: bool
    sources: int
    offers_now: int
    offers_future: int
    last_checked: datetime | None


class SelectResult(BaseModel):
    centers: list[CenterOut]
    collection: str | None = None   # mensaje si se lanzó una recogida


# ----------------------------- Fuentes ------------------------------------

class SourceBase(BaseModel):
    name: str
    store: str
    kind: SourceKind
    url: str
    active: bool = True
    center_id: int | None = None


class SourceCreate(SourceBase):
    pass


class SourceUpdate(BaseModel):
    name: str | None = None
    store: str | None = None
    kind: SourceKind | None = None
    url: str | None = None
    active: bool | None = None
    center_id: int | None = None


class CatalogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    url: str
    valid_from: date | None
    valid_to: date | None
    pages: int
    status: str | None = "active"
    offers_found: int | None = None
    times_seen: int | None = None
    failed_pages: str | None = None
    fetched_at: datetime
    last_seen: datetime | None = None


class CatalogHistoryOut(CatalogOut):
    source_id: int
    center_id: int | None
    source_name: str | None = None
    offers_now: int = 0              # ofertas que siguen guardadas de este folleto


class SourceOut(SourceBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    last_checked: datetime | None
    last_status: str
    last_error: str | None
    offers_count: int
    created_at: datetime
    catalogs: list[CatalogOut] = []


# ----------------------------- Ofertas ------------------------------------

class OfferOut(BaseModel):
    id: int
    source_id: int
    store: str
    center_id: int | None = None
    center_name: str | None = None
    product_name: str
    generic_name: str | None = None
    group_key: str | None = None
    brand: str | None = None
    category: str | None = None
    price: float                         # precio de 1 unidad
    original_price: float | None = None
    offer_note: str | None = None        # texto de la promo tal cual
    promo_kind: str | None = None        # none|nxm|nth_unit|bundle|percent|cashback
    promo_buy: int | None = None         # unidades que hay que comprar
    promo_pay_total: float | None = None  # lo que pagas por esas unidades
    promo_label: str | None = None       # "3x2: compra 3, pagas 6,00 €"
    effective_price: float | None = None  # precio final por unidad con promo
    effective_unit_price: float | None = None  # €/kg, €/l con promo
    quantity_value: float | None = None
    quantity_unit: str | None = None
    unit_price: float | None = None
    unit_label: str | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    is_future: bool = False
    origin: str = "web"                  # catalog | web | search
    reference: str | None = None         # "Catálogo «...» · hoja 3" o "Web del centro"
    catalog_id: int | None = None
    catalog_title: str | None = None
    catalog_from: date | None = None
    catalog_to: date | None = None
    page: int | None = None
    image_path: str | None = None        # "/offers/12/image" (miniatura) o URL externa
    interest: str | None = None          # 'interested' si coincide con tus compras habituales


class CompareItem(OfferOut):
    vs_best_pct: float | None = None     # % más caro que la mejor opción del grupo


class CompareGroup(BaseModel):
    unit_label: str | None
    best: CompareItem
    offers: list[CompareItem]


class OfferGroup(BaseModel):
    """Un artículo (ej. 'leche entera') con la mejor oferta de cada centro."""
    key: str
    name: str
    category: str | None
    image_path: str | None
    unit_label: str | None
    best_value: float | None             # mejor precio unitario (o por unidad) del grupo
    interest: str | None = None
    offers: list[CompareItem]            # una por centro, de más barata a más cara
    total_offers: int                    # todas las ofertas del grupo (todas las marcas)


# ----------------------- Compras habituales -----------------------

Status = Literal["interested", "discarded"]


class HabitualCreate(BaseModel):
    name: str
    status: Status = "interested"


class HabitualUpdate(BaseModel):
    name: str | None = None
    status: Status | None = None


class HabitualFromOffer(BaseModel):
    status: Status
    name: str | None = None


class HabitualOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    status: str
    created_at: datetime


# ----------------------- Mi lista -----------------------

class ShoppingItemCreate(BaseModel):
    name: str
    quantity: float = 1
    note: str | None = None


class ShoppingItemUpdate(BaseModel):
    name: str | None = None
    quantity: float | None = None
    note: str | None = None
    checked: bool | None = None


class ShoppingItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    quantity: float
    note: str | None
    checked: bool
    created_at: datetime
    best: OfferOut | None = None         # mejor oferta actual en tus centros (si la hay)


class ShoppingRow(BaseModel):
    item: ShoppingItemOut
    best: CompareItem | None
    alternatives: list[CompareItem]


class StoreTotal(BaseModel):
    store: str
    items: int
    total: float


class ShoppingPlan(BaseModel):
    rows: list[ShoppingRow]
    without_offers: list[ShoppingItemOut]
    by_store: list[StoreTotal]
    total: float


# ----------------------- Cesta -----------------------

class BasketAdd(BaseModel):
    name: str
    quantity: float = 1


class BasketUpdate(BaseModel):
    quantity: float | None = None
    name: str | None = None


class BasketItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    quantity: float
    offer_id: int | None
    shopping_item_id: int | None
    created_at: datetime
    image_path: str | None = None


class BasketLine(BaseModel):
    basket_item_id: int
    name: str
    quantity: float
    offer: OfferOut | None               # oferta elegida en este centro
    units_to_buy: float                  # unidades a coger (con la promo)
    cost: float
    tip: str | None = None               # "Lleva 3 para aprovechar el 3x2"


class CenterBasket(BaseModel):
    center_id: int
    center_name: str
    chain: str
    total: float
    found: int
    missing: list[str]
    lines: list[BasketLine]
    recommended: bool = False


class BasketPlan(BaseModel):
    items: list[BasketItemOut]
    centers: list[CenterBasket]          # recomendado primero, después el resto
    recommended_center_id: int | None


# ----------------------- Historial de compras -----------------------

class ShoppingBulk(BaseModel):
    items: list[ShoppingItemCreate]


class IdList(BaseModel):
    ids: list[int]


class PurchaseItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    quantity: float
    cost: float | None
    product_name: str | None


class PurchaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime
    center_id: int | None
    center_name: str | None
    total: float | None
    items: list[PurchaseItemOut]


class RecentItem(BaseModel):
    name: str
    quantity: float
    last_bought: datetime
    times: int                       # veces comprado en esas compras
    in_list: bool                    # ya está pendiente en Mi lista
