import asyncio
from typing import AsyncIterator

from miservice import MiIOService, MiNAService, miio_command

from xiaogpt.config import Config
from xiaogpt.tts.base import TTS
from xiaogpt.utils import calculate_tts_elapse


class MiTTS(TTS):
    def __init__(
        self, mina_service: MiNAService, device_id: str, config: Config
    ) -> None:
        super().__init__(mina_service, device_id, config)
        self.miio_service = MiIOService(mina_service.account)

    @staticmethod
    async def send(mina_service, miio_service, device_id, config, text):
        async with asyncio.timeout(10):
            if config.use_command:
                status = await miio_command(
                    miio_service, config.mi_did, f"{config.tts_command} {text}"
                )
                ok = type(status) is int and status == 0
            else:
                ok = await mina_service.text_to_speech(device_id, text)
            if not ok:
                raise OSError("Speaker rejected speech request")

    async def say(self, text: str) -> None:
        await self.send(
            self.mina_service, self.miio_service, self.device_id, self.config, text
        )

    async def synthesize(self, lang: str, text_stream: AsyncIterator[str]) -> None:
        async for text in text_stream:
            await self.say(text)
            await self.wait_for_duration(calculate_tts_elapse(text))
