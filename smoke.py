"""Live MCP protocol smoke test. Downloads C2977777 on first use."""

import asyncio
import json
import os

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from chipcontext.connect import config


async def run():
    launcher = json.loads(config("generic", board="examples/board.json")["content"])["mcpServers"][
        "chipcontext"
    ]
    # The stdio client filters custom environment variables by default.
    env = {k: os.environ[k] for k in ("CHIPCONTEXT_CACHE",) if k in os.environ}
    params = StdioServerParameters(**launcher, env=env)
    async with stdio_client(params) as streams, ClientSession(*streams) as s:
        info = await s.initialize()
        assert "prepare_context" in info.instructions
        tools = [t.name for t in (await s.list_tools()).tools]
        print(tools)
        assert set(tools) == {
            "prepare_context",
            "review_netlist",
            "review_part",
            "review_project",
            "context",
            "search",
            "project_context",
            "project_sync",
            "project_reference",
            "page_image",
            "inventory",
            "get_chip_profile",
            "check_update",
            "structure",
            "recognize",
            "get_reference_design",
            "reference_image",
        }
        # review_netlist reads only the local cache, even on a fresh install.
        brief = await s.call_tool("prepare_context", {"task": "核对 U1 引脚和供电"})
        assert not brief.isError and brief.structuredContent is None and len(brief.content) == 1, (
            brief
        )
        assert "8=V3 p.2" in brief.content[0].text and "power" in brief.content[0].text
        print("Task routing and portable launcher OK")
        archive = await s.call_tool("get_chip_profile", {"code": "C2977777", "topic": "pinout"})
        assert not archive.isError and archive.structuredContent["profile_hit"]
        assert archive.structuredContent["sha256"] in brief.content[0].text
        audit = await s.call_tool(
            "review_netlist",
            {
                "profile": "uart5",
                "netlist": {
                    "pins": {
                        "U1": [
                            "USB_DM",
                            "USB_DP",
                            "GND",
                            "NC",
                            "5V",
                            "MCU_RX",
                            "MCU_TX",
                            "V3_LOCAL",
                        ]
                    },
                    "parts": [],
                },
            },
        )
        assert not audit.isError and audit.structuredContent["issues"][0]["rule"] == "pins.net"
        print("Netlist diagnostics OK")
        r = await s.call_tool("project_context", {"ref": "U1"})
        assert not r.isError, r.content[0].text
        first = r.structuredContent["evidence"]["results"][0]["page"]
        print("pinout page", first)
        assert first == 2
        for _ in range(2):
            reply = await s.call_tool("structure", {"code": "C2977777", "page": first})
            assert not reply.isError, reply.content
            pins = reply.structuredContent["pinout"]["pins"]
            assert [v["name"] for v in pins] == [
                "UD+",
                "UD-",
                "GND",
                "RTS#",
                "VCC",
                "TXD",
                "RXD",
                "V3",
            ]
        assert reply.structuredContent["structure_cache_hit"]
        print("8 pins with page references, cached")
        general = await s.call_tool(
            "review_part",
            {
                "code": "C2977777",
                "package": "SOP-8",
                "expected_model": "CH340N",
                "connections": {
                    "pins": ["DP", "DM", "0", "NC", "0", "RX", "TX", "V3"],
                    "voltages": {"0": 0},
                },
            },
        )
        assert not general.isError and general.structuredContent["status"] == "conflict"
        assert "power.short" in [r["rule"] for r in general.structuredContent["issues"]]
        print("Package-specific supply conflict found")
        table = await s.call_tool("structure", {"code": "C2977777", "page": 5, "table": 3})
        record = table.structuredContent["candidates"][0]
        assert record["variant_explicit"] and record["row"] == 3
        assert record["values"]["min"] == "3.1" and record["unit_row"] == 2
        print("merged row resolved, other variant excluded")
        image = await s.call_tool("page_image", {"code": "C2977777", "page": first})
        assert image.content[0].type == "image"
        print("PNG bytes (base64)", len(image.content[0].data))
        ref = await s.call_tool("get_reference_design", {"code": "C2977777", "query": "统一供电"})
        result = ref.structuredContent
        entry = result["selected"]
        assert entry["id"] == "p8-2" and entry["image_kind"] == "crop"
        assert {
            item["ref"] for item in entry["components"] if item["hint"] == "omission_mentioned"
        } == {"X6", "C17", "C18"}
        assert [item["pin"] for item in entry["connections"][0]["target_pin_candidates"]] == [8, 5]
        diagram = await s.call_tool(
            "reference_image",
            {"code": "C2977777", "design": entry["id"], "sha256": result["sha256"]},
        )
        assert diagram.content[0].type == "image"
        print("Application section, diagram crop and conditional evidence OK")
        review = await s.call_tool("review_project", {"voltages": {"GND": 0}})
        assert not review.isError and review.structuredContent["chips"] == 2
        assert review.structuredContent["status"] == "unverified"
        sync = await s.call_tool("project_sync", {})
        assert sync.structuredContent["chips"] == 2
        board_ref = await s.call_tool("project_reference", {"ref": "U1", "query": "统一供电"})
        assert board_ref.structuredContent["reference"]["selected"]["id"] == "p8-2"
        wrong = await s.call_tool("project_context", {"ref": "U2"})
        assert wrong.isError
        print("U2 rejected")


if __name__ == "__main__":
    asyncio.run(run())
