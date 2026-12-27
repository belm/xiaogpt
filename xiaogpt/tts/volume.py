"""Apply one volume override for a complete spoken exchange."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime

from miservice import MiNAService

from xiaogpt.config import Config, valid_volume


def effective_volume(config: Config, now: datetime | None = None) -> int | None:
    """Snapshot the local schedule once per reply. An explicit mute always wins."""
    return scheduled_volume(config.ai_volume, config.quiet_hours, now or datetime.now())


def scheduled_volume(
    ai_volume: int | None, quiet_hours: dict | None, now: datetime
) -> int | None:
    if ai_volume == 0 or not quiet_hours:
        return ai_volume
    clock = now.strftime("%H:%M")
    start, end = quiet_hours["start"], quiet_hours["end"]
    if start < end:
        active = start <= clock < end
    else:
        active = clock >= start or clock < end
    return quiet_hours["volume"] if active else ai_volume


async def _read(service: MiNAService, device_id: str) -> int:
    async with asyncio.timeout(2.5):
        status = await service.player_get_status(device_id)
    volume = (status or {}).get("volume")
    if not valid_volume(volume):
        raise ValueError("Missing or invalid speaker volume")
    return volume


async def _set(service: MiNAService, device_id: str, volume: int) -> None:
    async with asyncio.timeout(2.5):
        if not await service.player_set_volume(device_id, volume):
            raise OSError("Speaker rejected volume change")


@asynccontextmanager
async def reply_volume(
    service: MiNAService,
    device_id: str,
    target: int | None,
    warn: Callable[[str], None],
) -> AsyncIterator[None]:
    # Zero silences the AI locally. Never mute the device to silence a reply.
    if target is None or target == 0:
        yield
        return
    try:
        original = await _read(service, device_id)
    except Exception:
        warn("无法读取音箱音量，本次回答沿用音箱当前音量")
        yield
        return
    if original == target:
        yield
        return

    async def restore():
        for attempt in range(2):
            try:
                # Leave the user's own changes alone, including a manual mute.
                if await _read(service, device_id) == target:
                    await _set(service, device_id, original)
                return
            except Exception:
                if attempt == 0:
                    await asyncio.sleep(0.2)
        warn("无法确认已恢复原音量，请检查音箱音量")

    try:
        try:
            await _set(service, device_id, target)
        except Exception:
            warn("设置 AI 回答音量失败，本次按音箱当前音量播报")
        yield
    finally:
        # A timed out or cancelled write may still have reached the speaker.
        # Finish cleanup before the listener closes its MiNA session.
        cleanup = asyncio.create_task(restore())
        try:
            await asyncio.shield(cleanup)
        except asyncio.CancelledError:
            await cleanup
            raise
