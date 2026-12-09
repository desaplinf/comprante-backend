from datetime import datetime, date
from typing import Literal
from pydantic import BaseModel, ConfigDict


class SourceBase(BaseModel):
    name: str
    store: str
    kind: Literal["catalog", "web"]
    url: str
    active: bool = True


class SourceCreate(SourceBase):
    pass


class SourceUpdate(BaseModel):
    name: str | None = None
    store: str | None = None
    kind: Literal["catalog", "web"] | None = None
    url: str | None = None
    active: bool | None = None


class SourceOut(SourceBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    last_checked: datetime | None
    last_status: str
    last_error: str | None
    offers_count: int
    created_at: datetime


class OfferOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    source_id: int
    store: str
    product_name: str
    brand: str | None
    category: str | None
    price: float
    original_price: float | None
    offer_note: str | None
    quantity_value: float | None
    quantity_unit: str | None
    unit_price: float | None
    unit_label: str | None
    valid_from: date | None
    valid_to: date | None
    image_url: str | None
    interest: str | None = None        # 'interested' si coincide con tus compras habituales


class CompareItem(OfferOut):
    vs_best_pct: float | None = None   # % más caro que la mejor opción del grupo


class CompareGroup(BaseModel):
    unit_label: str | None             # kg, l, ud (no se pueden mezclar)
    best: CompareItem
    offers: list[CompareItem]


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
    name: str | None = None   # nombre genérico opcional, ej. "leche entera"


class HabitualOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    status: str
    created_at: datetime


# ----------------------- Lista de la compra -----------------------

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


class ShoppingRow(BaseModel):
    item: ShoppingItemOut
    best: CompareItem | None
    alternatives: list[CompareItem]


class StoreTotal(BaseModel):
    store: str
    items: int
    total: float


class ShoppingPlan(BaseModel):
    rows: list[ShoppingRow]               # artículos de tu lista que tienen oferta
    without_offers: list[ShoppingItemOut]  # artículos sin ninguna oferta encontrada
    by_store: list[StoreTotal]            # cuánto gastarías en cada tienda comprando lo más barato
    total: float
