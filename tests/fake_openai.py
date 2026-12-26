"""Scripted OpenAI streams for tests. Imports nothing from `app`."""
import json
from types import SimpleNamespace


def chunk(content=None, tool_calls=None, finish_reason=None) -> SimpleNamespace:
    delta = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason=finish_reason)], usage=None)


def piece(index: int | None, id=None, name=None, arguments=None, **extra) -> SimpleNamespace:
    """A part of a tool call."""
    return SimpleNamespace(index=index, id=id, function=SimpleNamespace(name=name, arguments=arguments), **extra)


class FakeStream:
    """What `create(stream=True)` returns. An exception among the chunks is raised."""

    def __init__(self, *chunks):
        self.chunks = chunks
        self.closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        self.closed = True

    async def __aiter__(self):
        for item in self.chunks:
            if isinstance(item, Exception):
                raise item
            yield item


def says(content: str, usage=None) -> FakeStream:
    """A reply with text, in two pieces."""
    half = len(content) // 2
    pieces = [chunk(part) for part in (content[:half], content[half:]) if part]
    return FakeStream(*pieces, chunk(finish_reason="stop"), SimpleNamespace(choices=[], usage=usage))


def calls_raw(name: str, arguments: str, count: int = 1) -> FakeStream:
    """A reply that calls one tool, `count` times. The arguments come in two pieces."""
    half = len(arguments) // 2
    chunks = []
    for i in range(count):
        chunks.append(chunk(tool_calls=[piece(i, f"call-{name}-{i}", name, "")]))
        chunks += [chunk(tool_calls=[piece(i, arguments=part)]) for part in (arguments[:half], arguments[half:])]
    return FakeStream(*chunks, chunk(finish_reason="tool_calls"), SimpleNamespace(choices=[], usage=None))


def calls(name: str, count: int = 1, **arguments) -> FakeStream:
    return calls_raw(name, json.dumps(arguments), count)
