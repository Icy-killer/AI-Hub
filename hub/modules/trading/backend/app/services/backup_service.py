"""
💾 自动备份服务（迁入工作台版）

★ 迁入工作台后的变化：
   以前本模块独占一个 ``ai_trader.db``，备份就是把整个库文件拷一份。
   现在数据在工作台统一库 ``data/hub.db`` 里（**所有模块共用**），
   如果还「拷整个库」，就会：
     · 把别的模块的数据也卷进本模块的备份（越权）
     · 恢复时把别的模块的数据一起覆盖掉（危险）

   所以这里改成**只备份本模块的 ``trading_*`` 表**：
     1. 用 SQLite backup API 拿一份 hub.db 的一致性快照（临时文件）
     2. 从快照里把 ``trading_*`` 表复制进一个独立的
        ``hub/modules/trading/data/trading_backup.db``
     3. 删掉临时快照

   恢复时反过来：把备份里的 ``trading_*`` 表写回 hub.db，
   **不动其它模块的表**。

   备份目录：``hub/modules/trading/data/backups/``（模块私有，不污染工作台 backups/）
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.table_prefix import table_prefix, tbl

# 本模块拥有的表（逻辑名，不含前缀）
MODULE_TABLES: List[str] = [
    "users",
    "trade_positions",
    "trade_orders",
    "watchlists",
    "llm_decisions",
    "llm_providers",
    "stock_quotes",
    "app_settings",
    "conditional_orders",
    "intelligence_events",
]


class BackupService:
    """本模块数据（trading_* 表）的自动备份"""

    MAX_KEEP = 20          # 保留最近 20 份

    def __init__(self, data_dir: Optional[str] = None):
        self._data_dir = Path(data_dir) if data_dir else None

    # ---------------------------------------------------------------- 路径

    def _module_root(self) -> Path:
        """本模块根目录（hub/modules/trading）。"""
        return Path(__file__).resolve().parent.parent.parent

    def _dir(self) -> Path:
        """模块私有数据目录。"""
        if self._data_dir:
            p = Path(self._data_dir)
        else:
            p = self._module_root() / "data"
        try:
            p.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        return p

    def backup_dir(self) -> Path:
        d = self._dir() / "backups"
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        return d

    def backup_path(self) -> Path:
        """工作台统一库的位置（只读备份源）。"""
        try:
            from app.core.config import settings

            url = str(getattr(settings, "DATABASE_URL", "") or "")
            if url.startswith("sqlite"):
                raw = url.split("///", 1)[-1]
                if raw and raw != ":memory:":
                    p = Path(raw)
                    if not p.is_absolute():
                        p = Path.cwd() / p
                    return p
        except Exception:
            pass
        return Path(os.path.expanduser("~/Library/Application Support/老虎炒股/ai_trader.db"))

    def _module_db(self) -> Path:
        """模块自己的备份库（只含 trading_* 表）。"""
        return self._dir() / "trading_backup.db"

    # ---------------------------------------------------------------- 备份

    def _module_tables(self, conn: sqlite3.Connection) -> List[str]:
        """当前库里实际存在的本模块表。"""
        have = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        p = table_prefix()
        return [tbl(t) for t in MODULE_TABLES if tbl(t) in have]

    async def backup(self, tag: str = "auto") -> Dict[str, Any]:
        """做一次一致性备份（只含本模块的表）。

        ★ 重活（sqlite3 快照 + 复制）放到**线程**里跑：
          工作台统一库 hub.db 有几十 MB，同步做会**阻塞事件循环**，
          导致同一进程里后续的 HTTP 请求（向工作台拉模型配置）超时。
        """
        import asyncio

        try:
            return await asyncio.to_thread(self._backup_sync, tag)
        except Exception as e:
            return {"ok": False, "message": f"备份失败：{e}"}

    def _backup_sync(self, tag: str = "auto") -> Dict[str, Any]:
        """备份的同步实现（跑在线程里）。"""
        src = self.backup_path()
        if not src.exists():
            return {"ok": False, "message": "数据库不存在，跳过备份"}

        out_dir = self.backup_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dst = out_dir / f"trading.{stamp}.{tag}.bak"

        tmp = self._dir() / ".snapshot.tmp.db"
        try:
            # 1) 官方 backup API → 一致性快照
            src_conn = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
            tmp_conn = sqlite3.connect(str(tmp))
            src_conn.backup(tmp_conn)
            tmp_conn.close()
            src_conn.close()

            # 2) 从快照里挑出本模块的表，写进独立备份库
            snap = sqlite3.connect(str(tmp))
            snap.row_factory = sqlite3.Row
            names = self._module_tables(snap)

            out = sqlite3.connect(str(dst))
            for name in names:
                ddl = snap.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)
                ).fetchone()
                if ddl and ddl[0]:
                    out.execute(ddl[0])
                rows = snap.execute(f'SELECT * FROM "{name}"').fetchall()
                if rows:
                    cols = list(rows[0].keys())
                    ph = ", ".join("?" for _ in cols)
                    out.executemany(
                        f'INSERT INTO "{name}" ({", ".join(chr(34) + c + chr(34) for c in cols)}) '
                        f"VALUES ({ph})",
                        [tuple(r[c] for c in cols) for r in rows],
                    )
            out.commit()
            out.close()
            snap.close()
        except Exception as e:
            return {"ok": False, "message": f"备份失败：{e}"}
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass

        size = dst.stat().st_size if dst.exists() else 0
        self._cleanup()
        return {
            "ok": True,
            "path": str(dst),
            "size": size,
            "message": f"已备份 → {dst.name}（{size/1024:.0f} KB）",
        }

    def _cleanup(self) -> None:
        """清理超出保留份数的旧备份"""
        try:
            d = self.backup_dir()
            if not d.exists():
                return
            files = sorted(
                d.glob("trading.*.bak"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for f in files[self.MAX_KEEP:]:
                try:
                    f.unlink()
                except OSError:
                    pass
        except Exception:
            pass

    def list_backups(self) -> List[Dict[str, Any]]:
        """列出历史备份"""
        d = self.backup_dir()
        if not d.exists():
            return []
        out = []
        for f in sorted(d.glob("trading.*.bak"),
                       key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                st = f.stat()
                out.append({
                    "name": f.name,
                    "size": st.st_size,
                    "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
                })
            except OSError:
                continue
        return out

    def restore(self, name: str) -> Dict[str, Any]:
        """从备份恢复（只恢复 trading_* 表，不动其它模块）。"""
        src = self.backup_dir() / name
        if not src.exists():
            return {"ok": False, "message": "备份文件不存在"}
        cur = self.backup_path()
        try:
            # 先备份当前状态，避免恢复错了就没退路
            if cur.exists():
                stamp = time.strftime("%Y%m%d-%H%M%S")
                shutil.copy2(cur, self.backup_dir() / f"trading.{stamp}.before-restore.bak")

            bk = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
            bk.row_factory = sqlite3.Row
            names = self._module_tables(bk)

            dst = sqlite3.connect(str(cur))
            dst.execute("PRAGMA foreign_keys=OFF")
            for t in names:
                rows = bk.execute(f'SELECT * FROM "{t}"').fetchall()
                if not rows:
                    continue
                cols = list(rows[0].keys())
                dst.execute(f'DELETE FROM "{t}"')
                ph = ", ".join("?" for _ in cols)
                dst.executemany(
                    f'INSERT INTO "{t}" ({", ".join(chr(34) + c + chr(34) for c in cols)}) '
                    f"VALUES ({ph})",
                    [tuple(r[c] for c in cols) for r in rows],
                )
            dst.commit()
            dst.execute("PRAGMA foreign_keys=ON")
            dst.close()
            bk.close()
            return {"ok": True, "message": f"已从 {name} 恢复 {len(names)} 张表"}
        except Exception as e:
            return {"ok": False, "message": f"恢复失败：{e}"}

    def health_check(self) -> Dict[str, Any]:
        """
        启动自检：库是不是空的？有没有备份可救？
        """
        db = self.backup_path()
        info: Dict[str, Any] = {
            "db_exists": db.exists(),
            "db_size": db.stat().st_size if db.exists() else 0,
            "backups": len(self.list_backups()),
            "empty": False,
            "hint": "",
        }
        if not db.exists():
            info["empty"] = True
            info["hint"] = "数据库不存在 —— 可能是首次运行，也可能是被删了"
            return info

        try:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            row = conn.execute(f"select count(*) from {tbl('watchlists')}").fetchone()
            wl = row[0] if row else 0
            try:
                row2 = conn.execute(f"select count(*) from {tbl('trade_positions')}").fetchone()
                pos = row2[0] if row2 else 0
            except Exception:
                pos = -1
            conn.close()
            info["watchlist_count"] = wl
            info["position_count"] = pos
            if wl == 0 and pos == 0:
                info["empty"] = True
                info["hint"] = (
                    f"数据库是空的（自选股与持仓都是 0）—— "
                    f"你还有 {info['backups']} 份历史备份可以恢复"
                    if info["backups"] else "数据库是空的，且没有备份可恢复"
                )
        except Exception as e:
            info["hint"] = f"自检失败：{e}"
        return info


backup_service = BackupService()
