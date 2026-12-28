"""Process explicit privacy commands locally, before recording or routing a turn."""

import re
import time

from .memory import CREDENTIAL, IDLE_SECONDS, command

OPT_OUT = re.compile(
    r"(?:别|不要|不用|不必|无需|不准|禁止)(?:再|给我|把这(?:句|次|段|件事|轮)(?:话|对话)?)?"
    r"(?:记(?:住|录|下|忆)?|保存|留存|存档|保留)|(?:don't|do not) (?:remember|save|store)",
    re.I,
)
MODE = {
    "开启隐私模式": True,
    "打开隐私模式": True,
    "进入隐私模式": True,
    "关闭隐私模式": False,
    "退出隐私模式": False,
    "结束隐私模式": False,
}
LAST = {
    "忘掉刚才说的",
    "忘掉刚才说的话",
    "忘掉上一轮",
    "删除上一轮对话",
    "忘记刚才说的",
}
RECALL = {"你记得我什么", "你还记得我什么", "你记住了什么", "我有哪些长期记忆"}
CONFIRM = {"确认忘掉", "确认删除记忆", "取消忘掉", "取消删除记忆"}
FORGET = re.compile(
    r"^(?:请|帮我)?(?:忘掉|忘记|删除记忆)[，,：:\s]*(.*?)(?:这件事|这条记忆)?$"
)


def plain(query):
    return re.sub(r"\s+", "", query).strip("。，、,.！!？?")


def confidential(query):
    return bool(
        OPT_OUT.search(query)
        or OPT_OUT.search(plain(query))
        or CREDENTIAL.search(query)
    )


def opt_out_only(text):
    return OPT_OUT.fullmatch(
        re.sub(r"^(?:这(?:句话|句|件事|次|轮|段话)|本轮)[，,]?", "", text)
    )


def local(query):
    text = plain(query)
    return (
        text in MODE
        or text in LAST
        or text in RECALL
        or text in CONFIRM
        or bool(opt_out_only(text))
        or bool(FORGET.fullmatch(text))
    )


class Privacy:
    def __init__(self, store):
        self.store = store
        row = store.db.execute(
            "SELECT value FROM state WHERE name='private'"
        ).fetchone()
        self.enabled = bool(row and row[0])
        self.on_enable = None
        self.generation = 0
        self.last = {}
        self.pending = {}

    def set(self, enabled):
        if self.enabled == enabled:
            return
        self.store.db.execute(
            "INSERT OR REPLACE INTO state VALUES ('private',?)", (int(enabled),)
        )
        self.enabled = enabled
        if enabled and self.on_enable:
            self.on_enable()
        self.generation += 1
        self.last.clear()
        self.pending.clear()
        self.store.memory.changed()
        self.store.event("已开启隐私模式" if enabled else "已关闭隐私模式")

    def recorded(self, source, key):
        if key:
            self.last[source] = (key, time.monotonic())
        else:
            self.last.pop(source, None)

    def handle(self, config, source, query):
        memory = self.store.memory
        text = plain(query)
        pending = self.pending.pop(source, None)
        if text in MODE:
            self.set(MODE[text])
            if self.enabled:
                return "已开启隐私模式，暂停记录、记忆和提醒。提问仍会发送给当前模型。"
            return "已关闭隐私模式，恢复原来的记录和提醒设置。"
        if text not in LAST and (local(query) or command(query)):
            self.last.pop(source, None)
        if text in LAST:
            previous = self.last.pop(source, None)
            if not previous or time.monotonic() - previous[1] >= IDLE_SECONDS:
                return "这个入口没有可以删除的上一轮记录。"
            key = previous[0]
            if not self.store.db.execute(
                "SELECT 1 FROM conversations WHERE id=? AND source=?", (key, source)
            ).fetchone():
                return "上一轮记录已清除。"
            self.store.delete(key)
            self.generation += 1
            memory.clear(source)
            return "已删除上一轮本机对话，已保存的长期记忆需单独删除。"
        if text in RECALL or text in CONFIRM or (match := FORGET.fullmatch(text)):
            if self.enabled or not memory.active(config):
                return "当前无法访问共享记忆。"
            if text in CONFIRM:
                if text.startswith("取消"):
                    return "已取消。"
                if (
                    not pending
                    or time.monotonic() > pending[0]
                    or pending[1] != memory.revision
                    or pending[2] != config.profile_id
                ):
                    return "没有待确认的记忆，请重新指定。"
                memory.delete_note(pending[3])
                return "已删除这条长期记忆，原对话记录仍会保留。"
            notes = memory.notes()
            if text in RECALL:
                if not notes:
                    return "还没有长期记忆。"
                sample = "。".join(n["text"][:60] for n in notes[:3])
                return f"共记得{len(notes)}条，最近有，{sample}。"
            target = match[1].removeprefix("我")
            matches = [n for n in notes if target and target in plain(n["text"])]
            if len(matches) != 1:
                return "没有唯一匹配的记忆，请说得具体一些，或到后台查看。"
            note = matches[0]
            self.pending[source] = (
                time.monotonic() + 60,
                memory.revision,
                config.profile_id,
                note["id"],
            )
            return (
                f"要删除这条记忆吗？{note['text']}。请在一分钟内对同一助手说确认忘掉。"
            )
        if self.enabled and command(query):
            return "隐私模式下不会写入记忆。"
        if OPT_OUT.search(query) or OPT_OUT.search(text):
            self.last.pop(source, None)
            if opt_out_only(text):
                return "这句话不会保存在本机。"
            return None
        if memory.active(config):
            return memory.local_answer(query, source)
