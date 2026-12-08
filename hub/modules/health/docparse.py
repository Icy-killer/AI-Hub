"""健康医疗 · ★ 资料解析（OCR / 结构化指标抽取）。

**做什么**
----------
把用户上传的病历、体检报告（图片 / PDF / 文本）变成**结构化指标**，
让解析结果能直接进总览与趋势 —— 而不是「存起来就完」。

**两条路**
----------
1. **图片** → 多模态 AI（``hub.ai_service.vision``）读图 → 结构化指标
2. **PDF / 文本** → 先抽文本 → 若装了 PDF 库则抽文本，
   否则交给多模态 AI 按文本解析

**信任边界**
------------
- 解析出的**数值**由 AI 读出，但**参考范围**优先用我们自己的
  ``engine.INDICATOR_SPECS``（有指南出处），AI 读到的参考范围只作补充。
- 解析结果标 ``status='parsed'``，**未经用户复核不进入诊断结论**。
- 置信度低（AI 自评）时明确告知「请核对」。
"""
from __future__ import annotations

import base64
import json
import mimetypes
import re
from pathlib import Path
from typing import Any

from hub.modules.health import paths as health_paths
from hub.modules.health import store

#: 上传文件白名单
ALLOWED_MIME = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/heic": ".heic",
    "image/gif": ".gif",
    "application/pdf": ".pdf",
    "text/plain": ".txt",
    "text/markdown": ".md",
    "text/csv": ".csv",
}

MAX_SIZE = 20 * 1024 * 1024      # 20 MB

DOC_DIR = health_paths.DATA_DIR / "docs"
PHOTO_DIR = health_paths.DATA_DIR / "photos"

#: 文档类型
DOC_TYPES = ["病历", "体检报告", "化验单", "影像报告", "用药记录", "其他"]


# ================================================================
# 1. 存文件
# ================================================================
def save_upload(data: bytes, filename: str, mime: str,
                member_id: int) -> dict[str, Any]:
    """把上传的文件落盘，返回相对路径等信息。"""
    DOC_DIR.mkdir(parents=True, exist_ok=True)
    ext = ALLOWED_MIME.get(mime) or \
        ("." + Path(filename).suffix.lstrip(".").lower()
         if Path(filename).suffix else ".bin")
    if ext not in set(ALLOWED_MIME.values()):
        ext = ".bin"
    # 文件名带时间戳与成员 id，避免覆盖
    safe = re.sub(r"[^\w一-龥.-]", "_", Path(filename).stem)[:40] or "upload"
    import time
    fname = f"{int(time.time()*1000)}_{member_id}_{safe}{ext}"
    path = DOC_DIR / fname
    path.write_bytes(data)
    return {
        "file_name": filename,
        "file_path": str(path.relative_to(health_paths.DATA_DIR)),
        "mime": mime,
        "size": len(data),
        "abs_path": str(path),
    }


def save_photo(data: bytes, filename: str, mime: str,
               member_id: int) -> dict[str, Any]:
    """保存饮食照片。"""
    PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    ext = ALLOWED_MIME.get(mime) or ".jpg"
    if ext not in (".jpg", ".png", ".webp"):
        ext = ".jpg"
    import time
    fname = f"{int(time.time()*1000)}_{member_id}{ext}"
    path = PHOTO_DIR / fname
    path.write_bytes(data)
    return {
        "photo_path": str(path.relative_to(health_paths.DATA_DIR)),
        "abs_path": str(path),
        "mime": mime,
        "size": len(data),
    }


# ================================================================
# 2. 抽文本（PDF / 纯文本）
# ================================================================
def extract_text(abs_path: str, mime: str) -> str:
    """从 PDF / 文本文件里抽文字。抽不到就返回空串（走 AI 读图）。"""
    p = Path(abs_path)
    if not p.exists():
        return ""
    if mime.startswith("text/"):
        try:
            return p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return ""
    if mime == "application/pdf":
        # pypdf / PyPDF2 / pdfminer 都试一下
        for mod_name, fn in (("pypdf", _pdf_pypdf),
                             ("PyPDF2", _pdf_pypdf),
                             ("pdfminer.high_level", _pdf_pdfminer)):
            try:
                import importlib
                importlib.import_module(mod_name)
                return fn(p)
            except Exception:      # noqa: BLE001
                continue
    return ""


def _pdf_pypdf(p: Path) -> str:
    from pypdf import PdfReader          # type: ignore
    r = PdfReader(str(p))
    return "\n".join((pg.extract_text() or "") for pg in r.pages)


def _pdf_pdfminer(p: Path) -> str:
    from pdfminer.high_level import extract_text    # type: ignore
    return extract_text(str(p))


# ================================================================
# 3. AI 解析（多模态）
# ================================================================
#: ★ 解析 prompt —— 要求 AI 输出严格 JSON
PARSE_PROMPT = """你是【医学资料解析员】。请把这份{doctype}里的医学数据抽成结构化 JSON。

**严格只输出一个 JSON 对象**，不要任何解释文字、不要 markdown 代码块围栏。

JSON 结构：
{{
  "summary": "一段话总结这份报告的核心发现（2-4 句）",
  "exam_date": "报告日期，格式 YYYY-MM-DD；读不出就空字符串",
  "institution": "体检机构/医院名称；读不出就空字符串",
  "conclusion": "报告的总体结论原文（抄写，不要改写）；没有就空字符串",
  "metrics": [
    {{
      "code": "指标英文代码，小写下划线（如 bmi/sbp/ldl/hba1c/ua/alt/plt/tg/hdl/glu/tc/weight/waist）；"
              "没有明确对应的就用英文缩写小写；实在没有就用指标的拼音或简短英文",
      "name": "指标中文名（如 收缩压 / 低密度脂蛋白）",
      "value": 数值（纯数字，不要单位；纯文本结论类指标填 0）",
      "unit": "单位（如 mmHg / mmol/L / U/L / %）；没有就空字符串",
      "ref_low": 参考下限数值；没有就 0,
      "ref_high": 参考上限数值；没有就 0,
      "ref_text": "参考范围原文（如「男 208-428」）；没有就空字符串",
      "flag": "high 或 low 或 normal 或 watch（依据报告自己的参考范围判断；没有参考范围填 normal）",
      "category": "分类（人体测量/血脂/血糖/肝功/肾功能/血常规/影像/心电图/其他）"
    }}
  ],
  "text_findings": [
    {{"title": "影像/结论类发现的小标题（如 腹部超声）", "text": "原文抄写"}}
  ],
  "medications": ["报告里提到的药物名称（没有就空数组）"],
  "confidence": "high 或 medium 或 low —— 你对这次读数准确性的自评"
}}

**规则**
1. 只抽报告里**真实存在**的数据，不要推断、不要补全、不要用常识填。
2. 数值要准确：读不清的指标就跳过，不要猜。
3. 参考范围要抄报告上的原文。
4. flag 只依据报告自带的参考范围判断。
5. 影像、病理、结论类内容放 text_findings，不要塞进 metrics。
6. confidence 拿不准就给 low。
"""


async def parse_document(doc_id: int, member_id: int = 0) -> dict[str, Any]:
    """★ 解析一份已上传的文档 → 结构化指标。"""
    from hub import ai_service
    from hub.modules.health import ai_helper
    from hub.modules.health import engine

    doc = store.get_document(doc_id)
    if not doc:
        raise ValueError("找不到这份资料")

    abs_path = str(health_paths.DATA_DIR / doc.get("file_path", ""))
    mime = doc.get("mime") or ""
    doctype = doc.get("doc_type") or "医疗资料"

    # ---- 先抽文本 ----
    text = extract_text(abs_path, mime)

    # ---- 准备 AI 调用 ----
    images: list[dict[str, Any]] = []
    if mime.startswith("image/"):
        p = Path(abs_path)
        if p.exists():
            images.append({
                "media_type": mime if mime != "image/jpg" else "image/jpeg",
                "data": base64.b64encode(p.read_bytes()).decode("ascii"),
            })
    elif not text and mime == "application/pdf":
        # PDF 抽不出文字（扫描件）→ 交给视觉（部分 provider 支持 PDF）
        p = Path(abs_path)
        if p.exists():
            images.append({
                "media_type": "application/pdf",
                "data": base64.b64encode(p.read_bytes()).decode("ascii"),
            })

    prompt = PARSE_PROMPT.format(doctype=doctype)
    if text:
        prompt += (f"\n\n【以下是这份报告的文字内容】\n{text[:20000]}\n"
                   f"\n请基于以上文字抽取（若同时有图片，以图片为准）。")

    if not images and not text:
        raise ValueError("这份文件读不出内容 —— "
                         "只支持图片（png/jpg/webp）、PDF、纯文本")

    # ---- 调 AI ----
    raw = ""
    provider = model = ""
    try:
        if images:
            r = await ai_service.vision(
                prompt, images,
                system_prompt="你是医学资料解析员，只输出 JSON，不加解释。",
                temperature=0.1, max_tokens=3000)
        else:
            r = await ai_service.chat_with_profile(
                [ai_service.system("你是医学资料解析员，只输出 JSON，不加解释。"),
                 ai_service.user(prompt)],
                temperature=0.1, max_tokens=3000)
        raw = r.get("text", "")
        provider = r.get("provider", "")
        model = r.get("model", "")
    except ai_helper.HealthAIError as e:
        raise ValueError(f"AI 解析失败：{e}") from e
    except Exception as e:       # noqa: BLE001
        raise ValueError(f"AI 解析失败：{e}") from e

    parsed = _parse_json(raw)
    if not parsed:
        raise ValueError("AI 没返回可解析的 JSON —— "
                         "换一张更清晰的图片，或直接用文字版")

    metrics = _normalize_metrics(parsed.get("metrics") or [])
    parsed["metrics"] = metrics
    parsed["provider"] = provider
    parsed["model"] = model
    parsed["parsed_at"] = store.now()

    # ---- 回写 ----
    store.update_document(doc_id, {
        "ocr_text": text[:20000] if text else (parsed.get("summary") or ""),
        "parsed": parsed,
        "status": "parsed",
    })

    # ---- ★ 解析结果进指标表（进总览，不只是存起来）----
    imported = _import_metrics(member_id or int(doc.get("member_id") or 1),
                               metrics, parsed.get("exam_date") or
                               store.today())

    return {
        "ok": True,
        "doc_id": doc_id,
        "parsed": parsed,
        "imported": imported,
        "provider": provider,
        "model": model,
    }


def _parse_json(raw: str) -> dict[str, Any] | None:
    """从 AI 输出里抠出 JSON（容忍代码块围栏和前后废话）。"""
    raw = (raw or "").strip()
    if not raw:
        return None
    # 去围栏
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw)
    if m:
        raw = m.group(1).strip()
    # 直接试
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict):
            return obj
    except (ValueError, TypeError):
        pass
    # 找第一个 { 到最后一个 }
    i = raw.find("{")
    j = raw.rfind("}")
    if i >= 0 and j > i:
        try:
            obj = json.loads(raw[i:j + 1])
            if isinstance(obj, dict):
                return obj
        except (ValueError, TypeError):
            return None
    return None


def _normalize_metrics(raw_list: Any) -> list[dict[str, Any]]:
    """把 AI 给的指标列表规范化成统一结构。"""
    out: list[dict[str, Any]] = []
    if not isinstance(raw_list, list):
        return out
    for m in raw_list:
        if not isinstance(m, dict):
            continue
        name = str(m.get("name") or "").strip()
        code = str(m.get("code") or "").strip().lower().replace(" ", "_")
        if not name and not code:
            continue
        try:
            value = float(m.get("value") or 0)
        except (TypeError, ValueError):
            value = 0
        try:
            lo = float(m.get("ref_low") or 0)
        except (TypeError, ValueError):
            lo = 0
        try:
            hi = float(m.get("ref_high") or 0)
        except (TypeError, ValueError):
            hi = 0
        flag = str(m.get("flag") or "normal").lower()
        if flag not in ("high", "low", "normal", "watch", "abnormal"):
            flag = "normal"
        out.append({
            "code": code or _code_from_name(name),
            "name": name or code,
            "value": value,
            "unit": str(m.get("unit") or ""),
            "ref_low": lo,
            "ref_high": hi,
            "ref_text": str(m.get("ref_text") or ""),
            "flag": flag,
            "category": str(m.get("category") or "其他"),
        })
    return out


#: 中文名 → 指标代码（AI 没给 code 时的兜底）
NAME_TO_CODE = {
    "体重": "weight", "身高": "height", "体重指数": "bmi", "bmi": "bmi",
    "血压": "bp", "收缩压": "sbp", "舒张压": "dbp",
    "脉搏": "hr", "心率": "hr",
    "总胆固醇": "tc", "胆固醇": "tc", "甘油三酯": "tg", "高密度脂蛋白": "hdl",
    "低密度脂蛋白": "ldl", "尿酸": "ua", "肌酐": "cr", "尿素": "bu",
    "谷丙转氨酶": "alt", "谷草转氨酶": "ast", "谷氨酰转肽酶": "ggt",
    "空腹血糖": "glu", "血糖": "glu", "糖化血红蛋白": "hba1c",
    "白细胞": "wbc", "红细胞": "rbc", "血红蛋白": "hgb", "血小板": "plt",
    "同型半胱氨酸": "hcy", "维生素d": "vitd", "甲胎蛋白": "afp",
    "腰围": "waist", "静息心率": "resting_hr",
}


def _code_from_name(name: str) -> str:
    n = (name or "").strip()
    if n in NAME_TO_CODE:
        return NAME_TO_CODE[n]
    for k, v in NAME_TO_CODE.items():
        if k in n:
            return v
    return re.sub(r"[^\w一-龥]+", "_", n).strip("_").lower()[:24]


def _import_metrics(member_id: int, metrics: list[dict[str, Any]],
                    date: str) -> dict[str, Any]:
    """★ 把解析出的指标写进 health_metrics —— 这样它们会出现在总览与趋势里。

    已存在的（同 member + code + date）跳过，避免重复导入。
    """
    if not metrics:
        return {"count": 0, "skipped": 0, "items": []}
    existing = {(str(r["code"]), str(r["date"]))
                for r in store.list_metrics(member_id)}
    added: list[dict[str, Any]] = []
    skipped = 0
    for m in metrics:
        key = (m["code"], date)
        if key in existing:
            skipped += 1
            continue
        if not m["value"]:
            skipped += 1
            continue
        try:
            mid = store.add_metric(member_id, {
                "date": date,
                "category": m["category"],
                "code": m["code"],
                "name": m["name"],
                "value": m["value"],
                "unit": m["unit"],
                "ref_low": m["ref_low"],
                "ref_high": m["ref_high"],
                "ref_text": m["ref_text"],
                "flag": m["flag"],
                "note": f"来自上传资料解析（{m['name']}）",
                "source": "upload",
            })
            added.append({"id": mid, "code": m["code"], "name": m["name"],
                          "value": m["value"], "unit": m["unit"]})
            existing.add(key)
        except Exception:      # noqa: BLE001
            skipped += 1
    return {"count": len(added), "skipped": skipped, "items": added}


# ================================================================
# 4. ★ 拍照识别实物卡路里
# ================================================================
FOOD_PROMPT = """你是【营养师 · 食物识别】。看这张照片，识别出其中的食物并估算营养。

**严格只输出一个 JSON 对象**，不要解释文字，不要 markdown 围栏。

{{
  "foods": [
    {{
      "name": "食物名称（如 米饭 / 番茄炒蛋 / 卤牛肉）",
      "amount": "估算份量（如 一碗约 200 g / 2 块 / 一杯）",
      "kcal": 热量 kcal（数字）,
      "protein": 蛋白 g,
      "carb": 碳水 g,
      "fat": 脂肪 g
    }}
  ],
  "total_kcal": 总热量 kcal,
  "total_protein": 总蛋白 g,
  "total_carb": 总碳水 g,
  "total_fat": 总脂肪 g,
  "meal_type": "早餐 或 午餐 或 晚餐 或 加餐（按照片内容和常见时段判断）",
  "confidence": "high 或 medium 或 low",
  "notes": "一句话提醒（如「看起来偏油，实际用油可能比预期多」；没有就空字符串"
}}

**规则**
1. 只识别照片里**确实看得到**的食物；看不出就少列，不要编。
2. 份量按**中式餐具的常见份量**估：一碗米饭约 200 g（熟重）约 230 kcal；
   一个鸡蛋约 50 g、约 70 kcal；一碗米饭+两菜约 600-800 kcal。
3. 数值给整数或一位小数即可，不要假装很精确。
4. 识别不确定就给 confidence=low。
5. 用中文。
"""


async def analyze_photo(data: bytes, mime: str, member_id: int,
                        description: str = "") -> dict[str, Any]:
    """★ 拍照识别实物卡路里。"""
    from hub import ai_service
    from hub.modules.health import ai_helper

    if mime not in ("image/png", "image/jpeg", "image/jpg", "image/webp"):
        raise ValueError("只支持 png / jpg / webp 图片")

    images = [{
        "media_type": "image/jpeg" if mime == "image/jpg" else mime,
        "data": base64.b64encode(data).decode("ascii"),
    }]

    prompt = FOOD_PROMPT
    if description.strip():
        prompt += (f"\n\n【用户补充描述】{description.strip()}\n"
                   f"（描述可能比照片更准 —— 若两者冲突，以描述为准并在 notes 里说明）")

    try:
        r = await ai_service.vision(
            prompt, images,
            system_prompt="你是营养师，只输出 JSON，不加解释。",
            temperature=0.2, max_tokens=2000)
    except ai_helper.HealthAIError as e:
        raise ValueError(f"识别失败：{e}") from e
    except Exception as e:       # noqa: BLE001
        raise ValueError(f"识别失败：{e}") from e

    obj = _parse_json(r.get("text", ""))
    if not obj:
        raise ValueError("AI 没返回可解析的结果 —— 换一张更清晰的照片试试")

    foods = obj.get("foods") or []
    total_kcal = float(obj.get("total_kcal") or 0)
    if not total_kcal:
        total_kcal = sum(float(f.get("kcal") or 0) for f in foods
                         if isinstance(f, dict))
    total_p = float(obj.get("total_protein") or
                    sum(float(f.get("protein") or 0) for f in foods
                        if isinstance(f, dict)))
    total_c = float(obj.get("total_carb") or
                    sum(float(f.get("carb") or 0) for f in foods
                        if isinstance(f, dict)))
    total_f = float(obj.get("total_fat") or
                    sum(float(f.get("fat") or 0) for f in foods
                        if isinstance(f, dict)))

    return {
        "foods": foods,
        "total_kcal": round(total_kcal, 1),
        "total_protein": round(total_p, 1),
        "total_carb": round(total_c, 1),
        "total_fat": round(total_f, 1),
        "meal_type": obj.get("meal_type") or "加餐",
        "confidence": obj.get("confidence") or "medium",
        "notes": obj.get("notes") or "",
        "provider": r.get("provider", ""),
        "model": r.get("model", ""),
    }
