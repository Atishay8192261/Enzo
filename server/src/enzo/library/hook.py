"""Files a turn delivered join the Library when the turn ends (ADR 0042)."""

import uuid

from enzo.agent.delivery import Delivery
from enzo.agent.loop import StopReason
from enzo.library.store import Library
from enzo.store.repository import Store


class KeepDelivered:
    """A turn hook (``ConversationService``): after a turn is saved, the files its reply
    carries (ADR 0038) are kept in the Library, with the chat they were made in."""

    def __init__(self, library: Library, delivery: Delivery, store: Store) -> None:
        self._library = library
        self._delivery = delivery
        self._store = store

    async def turn_ended(self, conversation_id: uuid.UUID, stop: StopReason | None) -> None:
        if stop is None:
            return  # it crashed: nothing was saved, so nothing was delivered
        info = await self._store.conversation(conversation_id)
        if info is not None and info.temporary:
            return  # its files stay in the folder; the Library never finds them (ADR 0065)
        history = await self._store.history(conversation_id)
        files = self._delivery.of_turn(history)
        await self._library.delivered(conversation_id, [f.path for f in files])

    async def moved_on(self, conversation_id: uuid.UUID) -> None:
        return None

    async def stop(self, conversation_id: uuid.UUID) -> bool:
        return False
