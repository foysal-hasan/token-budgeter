"""The price list: built-in prices, and the ones an organization added or corrected."""

from __future__ import annotations

from uuid import UUID

from foundation.domain.errors import Conflict, InvalidInput, NotFound
from products.token_budgeter.domain.logs import OwnPrice
from products.token_budgeter.domain.prices import Price, Prices

from .ports import BudgetUnits

MAX_OWN_PRICES = 100


class PriceBook:
    def __init__(self, units: BudgetUnits, built_in: Prices):
        self._units, self.built_in = units, built_in

    async def own(self, org_id: UUID) -> list[OwnPrice]:
        async with self._units(org_id) as unit:
            return await unit.store.prices()

    async def active(self, org_id: UUID) -> Prices:
        return {**self.built_in, **{p.model: p.price for p in await self.own(org_id)}}

    async def save(self, org_id: UUID, model: str, price: Price, revision: int, actor: str) -> None:
        """Revision 0 adds a price. Logs that were read before keep the prices of that time."""
        async with self._units(org_id) as unit:
            await unit.store.lock()
            if revision:
                saved = await unit.store.change_price(model, price, revision, actor)
            else:
                if len(await unit.store.prices()) >= MAX_OWN_PRICES:
                    raise InvalidInput(f"You can add up to {MAX_OWN_PRICES} prices. Remove one first.")
                saved = await unit.store.add_price(model, price, actor)
            if not saved:
                raise Conflict("Someone else changed this price. Look at the list again.")

    async def delete(self, org_id: UUID, model: str) -> None:
        async with self._units(org_id) as unit:
            if not await unit.store.delete_price(model):
                raise NotFound("You have not added a price for this model.")
