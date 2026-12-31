"""Timed terminal input for the failure menu, without a blocking input worker."""

import asyncio
import os
import sys
import time

from trialchimp.presentation import case_line


async def read_choice(deadline):
    if os.name == "nt":
        import msvcrt

        pending = []
        overflow = 0
        special = False
        while time.monotonic() < deadline:
            if not msvcrt.kbhit():
                await asyncio.sleep(min(0.05, max(0, deadline - time.monotonic())))
                continue
            char = msvcrt.getwch()
            if special:
                special = False
            elif char in ("\x00", "\xe0"):
                special = True
            elif char in ("\x03", "\x1a"):
                raise KeyboardInterrupt
            elif char == "\r":
                print(flush=True)
                return "" if overflow else "".join(pending).strip()
            elif char == "\b":
                if overflow:
                    overflow -= 1
                elif pending:
                    pending.pop()
                    print("\b \b", end="", flush=True)
            elif len(pending) >= 128:
                overflow += 1
            else:
                pending.append(char)
                print(char if char in "1234" else "*", end="", flush=True)
            await asyncio.sleep(0)
    else:
        import select

        fd = sys.stdin.fileno()
        while time.monotonic() < deadline:
            if select.select([fd], [], [], 0)[0]:
                raw = os.read(fd, 4096)
                if not raw:
                    raise EOFError
                return raw.decode("ascii", errors="replace").strip()
            await asyncio.sleep(min(0.05, max(0, deadline - time.monotonic())))
    raise TimeoutError


async def failure_decision(result, deadline):
    print(f"Case {result.case_id or result.index} did not pass.", flush=True)
    while True:
        remaining = max(0, int(deadline - time.monotonic() + 0.999))
        print(f"[1] Details  [2] Until next failure  [3] Continue all  [4] Stop ({remaining}s left): ",
              end="", flush=True)
        try:
            choice = await read_choice(deadline)
        except EOFError:
            raise KeyboardInterrupt from None
        except (TimeoutError, asyncio.CancelledError, KeyboardInterrupt):
            print(flush=True)
            raise
        if choice == "1":
            print(case_line(result), flush=True)
        elif choice in ("2", "3", "4"):
            return {"2": "next", "3": "all", "4": "stop"}[choice]
        else:
            print("Choose 1, 2, 3 or 4.", flush=True)
