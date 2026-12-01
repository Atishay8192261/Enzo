"""What Enzo keeps about the user's Telegram bot: never the token (that is in the vault)."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from enzo.store.schema import TelegramBotRow, TelegramChatRow


@dataclass(frozen=True, slots=True)
class BotState:
    bot_id: int
    username: str | None
    offset: int
    owner_user_id: int | None
    owner_chat_id: int | None
    owner_name: str | None
    paired_at: datetime | None
    timezone: str | None
    deliver: bool
    conversation_id: uuid.UUID | None

    @property
    def paired(self) -> bool:
        return self.owner_user_id is not None and self.owner_chat_id is not None


def _state(row: TelegramBotRow) -> BotState:
    return BotState(
        bot_id=row.bot_id,
        username=row.username,
        offset=row.update_offset,
        owner_user_id=row.owner_user_id,
        owner_chat_id=row.owner_chat_id,
        owner_name=row.owner_name,
        paired_at=row.paired_at,
        timezone=row.timezone,
        deliver=row.deliver,
        conversation_id=row.conversation_id,
    )


class TelegramStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def hello(self, bot_id: int, username: str | None) -> BotState:
        """The bot Enzo now reads (from getMe): its row, made the first time."""
        async with self._sessions.begin() as session:
            await session.execute(
                insert(TelegramBotRow)
                .values(bot_id=bot_id, username=username)
                .on_conflict_do_update(index_elements=["bot_id"], set_={"username": username})
            )
            row = await session.get_one(TelegramBotRow, bot_id, populate_existing=True)
            return _state(row)

    async def get(self, bot_id: int) -> BotState | None:
        async with self._sessions() as session:
            row = await session.get(TelegramBotRow, bot_id)
            return _state(row) if row else None

    async def claim(self, bot_id: int, update_id: int) -> bool:
        """Move past ``update_id`` before handling it. False: it was handled already (by an
        earlier run, or another gateway on the same database), so it is skipped."""
        async with self._sessions.begin() as session:
            moved = await session.execute(
                update(TelegramBotRow)
                .where(
                    TelegramBotRow.bot_id == bot_id,
                    TelegramBotRow.update_offset <= update_id,
                )
                .values(update_offset=update_id + 1)
                .returning(TelegramBotRow.bot_id)
            )
            return moved.first() is not None

    async def pair(
        self,
        bot_id: int,
        *,
        user_id: int,
        chat_id: int,
        name: str,
        timezone: str | None,
        conversation_id: uuid.UUID,
    ) -> BotState:
        async with self._sessions.begin() as session:
            await session.execute(
                update(TelegramBotRow)
                .where(TelegramBotRow.bot_id == bot_id)
                .values(
                    owner_user_id=user_id,
                    owner_chat_id=chat_id,
                    owner_name=name,
                    paired_at=datetime.now(UTC),
                    timezone=timezone,
                    conversation_id=conversation_id,
                )
            )
            # Groups were the last owner's: they start over with the new one.
            await session.execute(delete(TelegramChatRow).where(TelegramChatRow.bot_id == bot_id))
            row = await session.get_one(TelegramBotRow, bot_id, populate_existing=True)
            return _state(row)

    async def unpair(self, bot_id: int) -> None:
        async with self._sessions.begin() as session:
            await session.execute(
                update(TelegramBotRow)
                .where(TelegramBotRow.bot_id == bot_id)
                .values(owner_user_id=None, owner_chat_id=None, owner_name=None, paired_at=None)
            )
            await session.execute(delete(TelegramChatRow).where(TelegramChatRow.bot_id == bot_id))

    async def unpair_all(self) -> None:
        """Signed out: no bot answers anyone until it is paired again."""
        async with self._sessions.begin() as session:
            await session.execute(
                update(TelegramBotRow).values(
                    owner_user_id=None, owner_chat_id=None, owner_name=None, paired_at=None
                )
            )
            await session.execute(delete(TelegramChatRow))

    async def set_deliver(self, bot_id: int, *, on: bool) -> None:
        async with self._sessions.begin() as session:
            await session.execute(
                update(TelegramBotRow).where(TelegramBotRow.bot_id == bot_id).values(deliver=on)
            )

    async def set_conversation(self, bot_id: int, conversation_id: uuid.UUID) -> None:
        async with self._sessions.begin() as session:
            await session.execute(
                update(TelegramBotRow)
                .where(TelegramBotRow.bot_id == bot_id)
                .values(conversation_id=conversation_id)
            )

    async def group(self, bot_id: int, chat_id: int) -> uuid.UUID | None:
        async with self._sessions() as session:
            row = await session.get(TelegramChatRow, (bot_id, chat_id))
            return row.conversation_id if row else None

    async def add_group(
        self, bot_id: int, chat_id: int, conversation_id: uuid.UUID, title: str | None
    ) -> None:
        async with self._sessions.begin() as session:
            session.add(
                TelegramChatRow(
                    bot_id=bot_id, chat_id=chat_id, conversation_id=conversation_id, title=title
                )
            )

    async def chat_of(self, bot_id: int, conversation_id: uuid.UUID) -> int | None:
        """Where a chat of Enzo's lives in Telegram: the owner's private chat or a group.
        None: it is not a Telegram chat (a button can never decide anything else)."""
        async with self._sessions() as session:
            bot = await session.get(TelegramBotRow, bot_id)
            if bot is not None and bot.conversation_id == conversation_id:
                return bot.owner_chat_id
            found = await session.scalar(
                select(TelegramChatRow.chat_id).where(
                    TelegramChatRow.bot_id == bot_id,
                    TelegramChatRow.conversation_id == conversation_id,
                )
            )
            return int(found) if found is not None else None
