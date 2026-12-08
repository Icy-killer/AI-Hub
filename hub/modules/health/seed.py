"""健康医疗 · 初始化（从 IMA 家庭健康档案灌数据）。

**数据来源**：IMA「过往使用」知识库
- ``20261013_aihu_KB-10-家庭/贾虎-2024-09-体检报告.md``
- ``20261013_aihu_KB-10-家庭/贾虎-2025-08-体检报告.md``
- ``20261013_aihu_KB-10-家庭/贾虎-2026-06-体检报告.md``
- ``文心_2026-08-26-健康档案_wenxin-agent-01_个人基础信息.md``
- ``文心_2026-08-26-健康档案_wenxin-agent-02_历年指标趋势.md``
- ``文心_2026-08-26-健康档案_wenxin-agent-03_风险评估.md``
- ``文心_2026-08-26-健康档案_wenxin-agent-05_健康行动方案（分层·可执行版）.md``
- ``20261022-213000_02-资料_健康档案_3年趋势.md``

**原则**：指标**照抄** IMA 的原始数值，不改不猜；
参考区间照抄报告。影像/结论类用 ``text_value`` 存原文。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from hub import db                                     # noqa: E402
from hub.modules.health import knowledge as K           # noqa: E402
from hub.modules.health import store                   # noqa: E402

# ================================================================
# 成员
# ================================================================
MEMBERS = [
    {
        "name": "贾虎", "relation": "本人", "gender": "男",
        "birthday": "1992-01-03", "height_cm": 173.0, "weight_kg": 93.2,
        "blood_type": "",
        "allergies": "青霉素过敏史未记录（用药前必须主动核实）",
        "chronic": "代谢综合征（2025 体检确诊）、脂肪肝、高尿酸血症、"
                   "血脂异常、幽门螺杆菌感染、胆囊多发息肉样病变",
        "surgeries": "2026 泌尿系结石行碎石治疗",
        "family_history": "父亲已故（详情待补）；兄弟姐妹情况待补",
        "meds_current": "无（在用药物待确认）",
        "lifestyle": "不吸烟；2025 体检记录「饮酒 10 年左右，每周 2 次」；"
                     "久坐办公；颈椎 5/6 椎间盘突出，低头习惯相关",
        "source": "ima",
        "note": "美的集团家用空调事业部 GTM 部长｜工卡 11319980｜"
                "体检机构：和祐国际医院体检中心｜2026-08-26 由文心（家庭医生）完成"
                "4 年风险评估与分层行动方案",
    },
    {
        "name": "王如雪", "relation": "妻子", "gender": "女",
        "birthday": "2000-11-14", "height_cm": 167.0, "weight_kg": 52.5,
        "allergies": "未记录",
        "chronic": "未做系统体检，暂无记录",
        "surgeries": "无",
        "family_history": "父亲王忠义、母亲（岳母）",
        "meds_current": "无",
        "lifestyle": "待补充",
        "source": "ima",
        "note": "★ 她的健康档案基本空白 —— 建议补一次系统体检。"
                "身高 167 cm、体重 52.5 kg、BMI 18.8（偏瘦，属正常范围下限）",
    },
    {
        "name": "贾煜辰", "relation": "女儿", "gender": "女",
        "birthday": "2024-12-29", "height_cm": 0.0, "weight_kg": 0.0,
        "allergies": "未记录",
        "chronic": "无",
        "surgeries": "无",
        "family_history": "父亲贾虎有代谢综合征、幽门螺杆菌感染史",
        "meds_current": "无",
        "lifestyle": "婴儿",
        "source": "ima",
        "note": "★ 重点：Hp 有家庭内传播可能 —— 喂养方式要避免咀嚼喂食、"
                "不共用餐具。疫苗与生长曲线待补",
    },
    {
        "name": "赵月平", "relation": "母亲", "gender": "女",
        "birthday": "", "height_cm": 0.0, "weight_kg": 0.0,
        "allergies": "未记录",
        "chronic": "健康档案未入库（IMA 明确标注「待补充」）",
        "surgeries": "无",
        "family_history": "配偶已故",
        "meds_current": "无",
        "lifestyle": "独居，河南平顶山",
        "source": "ima",
        "note": "★ 她的健康档案完全空白 —— IMA 标注「健康档案未入库」。"
                "母亲节 5 月第二个周日；独居需关注血压与跌倒风险",
    },
]

# ================================================================
# 贾虎 · 4 年体检指标（照抄和祐国际医院报告）
# ================================================================
#: (date, category, code, name, value, unit, ref_low, ref_high, flag, text_value, note)
METRICS: list[tuple] = [
    # ---------- 2023-08-06 ----------
    ("2023-08-06", "人体测量", "height", "身高", 174.5, "cm", 0, 0, "normal", "", ""),
    ("2023-08-06", "人体测量", "weight", "体重", 94.9, "kg", 0, 0, "normal", "", ""),
    ("2023-08-06", "人体测量", "bmi", "BMI", 31.17, "", 18.5, 23.9, "high", "", "肥胖"),
    ("2023-08-06", "人体测量", "sbp", "收缩压", 110, "mmHg", 90, 139, "normal", "", ""),
    ("2023-08-06", "人体测量", "dbp", "舒张压", 73, "mmHg", 60, 89, "normal", "", ""),
    ("2023-08-06", "血脂", "tc", "总胆固醇", 6.05, "mmol/L", 0, 5.2, "high", "", ""),
    ("2023-08-06", "血脂", "tg", "甘油三酯", 1.90, "mmol/L", 0, 1.7, "high", "", ""),
    ("2023-08-06", "血脂", "hdl", "高密度脂蛋白", 1.11, "mmol/L", 1.04, 99, "normal", "", ""),
    ("2023-08-06", "血脂", "ldl", "低密度脂蛋白", 4.50, "mmol/L", 0, 3.37, "high", "", ""),
    ("2023-08-06", "血糖", "glu", "空腹血糖", 4.98, "mmol/L", 3.9, 6.11, "normal", "", ""),
    ("2023-08-06", "血糖", "hba1c", "糖化血红蛋白", 5.3, "%", 4.0, 6.0, "normal", "", ""),
    ("2023-08-06", "肾功能", "ua", "尿酸", 469, "μmol/L", 208, 428, "high", "", ""),
    ("2023-08-06", "肝功", "alt", "谷丙转氨酶", 34, "U/L", 0, 50, "normal", "", ""),
    ("2023-08-06", "肝功", "ast", "谷草转氨酶", 19, "U/L", 0, 40, "normal", "", ""),
    ("2023-08-06", "血常规", "plt", "血小板", 409, "×10⁹/L", 125, 350, "high", "", ""),
    ("2023-08-06", "其他", "hcy", "同型半胱氨酸", 10.05, "μmol/L", 0, 15, "normal", "", ""),
    ("2023-08-06", "其他", "hp_antibody", "幽门螺杆菌抗体", 50, "", 0, 15, "high", "",
     "提示曾经感染"),
    ("2023-08-06", "影像", "us_abdomen", "腹部B超", 0, "", 0, 0, "watch", "",
     "脂肪肝（轻度）+ 胆囊息肉 + 脾胰未见异常"),
    ("2023-08-06", "心电图", "ecg", "心电图", 0, "", 0, 0, "watch", "",
     "窦性心动过缓 + 逆钟向转位"),
    ("2023-08-06", "感染免疫", "hepatitis_b_sa", "乙肝表面抗原", 0, "", 0, 0, "normal", "",
     "阴性"),
    ("2023-08-06", "感染免疫", "hepatitis_b_sa_antibody", "乙肝表面抗体", 0, "", 0, 0,
     "normal", "", "阳性（有免疫力）"),

    # ---------- 2024-09-08 ----------
    ("2024-09-08", "人体测量", "height", "身高", 174.5, "cm", 0, 0, "normal", "", ""),
    ("2024-09-08", "人体测量", "weight", "体重", 93.3, "kg", 0, 0, "normal", "", ""),
    ("2024-09-08", "人体测量", "bmi", "BMI", 30.64, "", 18.5, 23.9, "high", "", "肥胖"),
    ("2024-09-08", "人体测量", "sbp", "收缩压", 115, "mmHg", 90, 139, "normal", "", ""),
    ("2024-09-08", "人体测量", "dbp", "舒张压", 78, "mmHg", 60, 89, "normal", "", ""),
    ("2024-09-08", "血脂", "tc", "总胆固醇", 5.60, "mmol/L", 0, 5.2, "high", "", ""),
    ("2024-09-08", "血脂", "tg", "甘油三酯", 1.33, "mmol/L", 0, 1.7, "normal", "", ""),
    ("2024-09-08", "血脂", "hdl", "高密度脂蛋白", 1.20, "mmol/L", 1.04, 99, "normal", "", ""),
    ("2024-09-08", "血脂", "ldl", "低密度脂蛋白", 4.11, "mmol/L", 0, 3.37, "high", "", ""),
    ("2024-09-08", "血糖", "glu", "空腹血糖", 5.07, "mmol/L", 3.9, 6.11, "normal", "", ""),
    ("2024-09-08", "血糖", "hba1c", "糖化血红蛋白", 5.3, "%", 4.0, 6.0, "normal", "", ""),
    ("2024-09-08", "肾功能", "ua", "尿酸", 428.5, "μmol/L", 208, 428, "high", "",
     "临界超标"),
    ("2024-09-08", "肝功", "alt", "谷丙转氨酶", 18.3, "U/L", 0, 50, "normal", "", ""),
    ("2024-09-08", "肝功", "ast", "谷草转氨酶", 11.7, "U/L", 0, 40, "normal", "", ""),
    ("2024-09-08", "肝功", "gastrin17", "胃泌素17", 10.63, "pmol/L", 1, 7, "high", "",
     "偏高，提示胃窦炎症/萎缩风险"),
    ("2024-09-08", "血常规", "plt", "血小板", 372, "×10⁹/L", 125, 350, "high", "", ""),
    ("2024-09-08", "其他", "hcy", "同型半胱氨酸", 12.80, "μmol/L", 0, 15, "normal", "", ""),
    ("2024-09-08", "其他", "hp_antibody", "幽门螺杆菌抗体", 37, "", 0, 15, "high", "", ""),
    ("2024-09-08", "其他", "hp_c13", "幽门螺杆菌C13呼气", 0, "", 0, 0, "high", "",
     "阳性 —— 当前活动性感染"),
    ("2024-09-08", "影像", "us_abdomen", "腹部B超", 0, "", 0, 0, "watch", "",
     "脂肪肝 + 胆囊息肉 + 脾胰未见异常"),
    ("2024-09-08", "心电图", "ecg", "心电图", 0, "", 0, 0, "watch", "",
     "窦性心动过缓伴不齐"),

    # ---------- 2025-08-05 ----------
    ("2025-08-05", "人体测量", "height", "身高", 174.5, "cm", 0, 0, "normal", "", ""),
    ("2025-08-05", "人体测量", "weight", "体重", 94.3, "kg", 0, 0, "normal", "", ""),
    ("2025-08-05", "人体测量", "bmi", "BMI", 30.97, "", 18.5, 23.9, "high", "", "肥胖"),
    ("2025-08-05", "人体测量", "sbp", "收缩压", 116, "mmHg", 90, 139, "normal", "", ""),
    ("2025-08-05", "人体测量", "dbp", "舒张压", 77, "mmHg", 60, 89, "normal", "", ""),
    ("2025-08-05", "血脂", "tc", "总胆固醇", 5.96, "mmol/L", 0, 5.2, "high", "", ""),
    ("2025-08-05", "血脂", "tg", "甘油三酯", 2.42, "mmol/L", 0, 1.7, "high", "",
     "4 年最高"),
    ("2025-08-05", "血脂", "hdl", "高密度脂蛋白", 0.95, "mmol/L", 1.04, 99, "low", "",
     "4 年最低"),
    ("2025-08-05", "血脂", "ldl", "低密度脂蛋白", 4.25, "mmol/L", 0, 3.37, "high", "", ""),
    ("2025-08-05", "血糖", "glu", "空腹血糖", 4.88, "mmol/L", 3.9, 6.11, "normal", "", ""),
    ("2025-08-05", "血糖", "hba1c", "糖化血红蛋白", 5.7, "%", 4.0, 6.0, "normal", "",
     "接近上限"),
    ("2025-08-05", "肾功能", "ua", "尿酸", 468.2, "μmol/L", 208, 428, "high", "", ""),
    ("2025-08-05", "肝功", "alt", "谷丙转氨酶", 26.9, "U/L", 0, 50, "normal", "", ""),
    ("2025-08-05", "肝功", "ast", "谷草转氨酶", 13.3, "U/L", 0, 40, "normal", "", ""),
    ("2025-08-05", "血常规", "plt", "血小板", 388, "×10⁹/L", 125, 350, "high", "", ""),
    ("2025-08-05", "其他", "hcy", "同型半胱氨酸", 12.78, "μmol/L", 0, 15, "normal", "", ""),
    ("2025-08-05", "其他", "hp_c13", "幽门螺杆菌C13呼气", 22.2, "", 0, 0, "high", "",
     "阳性 —— 连续第 2 年未根治"),
    ("2025-08-05", "其他", "ca724", "CA724", 6.98, "", 0, 7, "watch", "", "临界"),
    ("2025-08-05", "影像", "us_abdomen", "腹部B超", 0, "", 0, 0, "watch", "",
     "脂肪肝 + 胆囊隆起性病变 + 脾胰未见异常；"
     "胆囊最大息肉 0.8×0.5 cm"),
    ("2025-08-05", "影像", "mri_head", "头颅MRI", 0, "", 0, 0, "watch", "",
     "部分空泡蝶鞍，垂体变小；鼻咽后壁黏膜稍增厚约 5 mm"),
    ("2025-08-05", "影像", "gastroscopy", "无痛胃镜+病理", 0, "", 0, 0, "high", "",
     "胃窦黏膜红白相间以白为主，血管透见（萎缩性改变）；"
     "病理：中度慢性活动性胃炎 HP+，特殊染色查见幽门螺杆菌，慢性萎缩性胃炎；"
     "报告建议 2-3 年定期复查胃镜"),
    ("2025-08-05", "影像", "colonoscopy", "无痛结肠镜", 0, "", 0, 0, "normal", "",
     "回盲部及全大肠黏膜未见异常，Boston 评分 7 分；建议 3-5 年复查"),
    ("2025-08-05", "心电图", "ecg", "心电图", 0, "", 0, 0, "watch", "",
     "窦性心动过缓伴不齐 + 逆钟向转位，心率 57 次/分"),
    ("2025-08-05", "影像", "echo", "心脏彩超", 0, "", 0, 0, "watch", "",
     "LVIDd 49mm / LVIDs 31mm；二尖瓣、三尖瓣关闭欠佳，轻度返流；"
     "室间隔完整，心包正常"),

    # ---------- 2026-06-26 ----------
    ("2026-06-26", "人体测量", "height", "身高", 173.0, "cm", 0, 0, "watch", "",
     "较 2023 矮 1.5 cm，需关注（可能与体态/椎间盘相关）"),
    ("2026-06-26", "人体测量", "weight", "体重", 93.2, "kg", 0, 0, "normal", "", ""),
    ("2026-06-26", "人体测量", "bmi", "BMI", 31.1, "", 18.5, 23.9, "high", "",
     "营养评估：肥胖（较 2023 退化）"),
    ("2026-06-26", "人体测量", "sbp", "收缩压", 113, "mmHg", 90, 139, "normal", "", ""),
    ("2026-06-26", "人体测量", "dbp", "舒张压", 79, "mmHg", 60, 89, "normal", "", ""),
    ("2026-06-26", "人体测量", "hr", "心率", 77, "次/分", 60, 100, "normal", "",
     "较 2025 的 57 回升"),
    ("2026-06-26", "血脂", "tc", "总胆固醇", 5.74, "mmol/L", 0, 5.2, "high", "", ""),
    ("2026-06-26", "血脂", "tg", "甘油三酯", 1.86, "mmol/L", 0, 1.7, "high", "", ""),
    ("2026-06-26", "血脂", "hdl", "高密度脂蛋白", 1.19, "mmol/L", 1.04, 99, "normal", "", ""),
    ("2026-06-26", "血脂", "ldl", "低密度脂蛋白", 4.12, "mmol/L", 0, 3.37, "high", "",
     "4 年持续超标 22%-34%"),
    ("2026-06-26", "血糖", "glu", "空腹血糖", 5.36, "mmol/L", 3.9, 6.11, "normal", "",
     "正常偏高"),
    ("2026-06-26", "血糖", "hba1c", "糖化血红蛋白", 5.3, "%", 4.0, 6.0, "normal", "", ""),
    ("2026-06-26", "肾功能", "ua", "尿酸", 440.8, "μmol/L", 208, 428, "high", "",
     "4 年全高；伴泌尿系结石碎石史"),
    ("2026-06-26", "肝功", "alt", "谷丙转氨酶", 27.1, "U/L", 0, 50, "normal", "", ""),
    ("2026-06-26", "肝功", "ast", "谷草转氨酶", 18.4, "U/L", 0, 40, "normal", "", ""),
    ("2026-06-26", "肝功", "gastrin17", "胃泌素17", 5.29, "pmol/L", 1, 7, "normal", "",
     "较 2024 恢复正常"),
    ("2026-06-26", "血常规", "plt", "血小板", 386, "×10⁹/L", 125, 350, "high", "",
     "未达 450 增多症标准"),
    ("2026-06-26", "其他", "hcy", "同型半胱氨酸", 12.00, "μmol/L", 0, 15, "normal", "", ""),
    ("2026-06-26", "其他", "hp_c13", "幽门螺杆菌C13呼气", 9.7, "", 0, 0, "high", "",
     "阳性 —— 连续第 3 年未根治"),
    ("2026-06-26", "其他", "ca724", "CA724", 6.53, "", 0, 7, "normal", "",
     "较 2024/2025 已回落正常"),
    ("2026-06-26", "影像", "us_abdomen", "腹部B超", 0, "", 0, 0, "watch", "",
     "脂肪肝 + 胆囊多发息肉样病变（最大一枚 0.8×0.5 cm，与去年同尺寸未增大）"
     " + 脾胰未见异常"),
    ("2026-06-26", "影像", "ct_chest", "胸部低剂量CT", 0, "", 0, 0, "watch", "",
     "右肺上叶尖段实性结节约 2mm×2mm；右肺中叶内侧段少许条索状密度增高影（纤维灶）"),
    ("2026-06-26", "影像", "mri_cervical", "颈椎MRI", 0, "", 0, 0, "watch", "",
     "颈 5/6 椎间盘向后轻微（中央型）突出；颈椎生理曲度变直；轻度骨质增生；"
     "无椎管狭窄、无脊髓受压信号。报告推荐适度游泳、八段锦"),
    ("2026-06-26", "影像", "us_carotid", "颈动脉+椎动脉彩超", 0, "", 0, 0, "normal", "",
     "未见明显异常 —— 血管尚无结构性损伤，是好消息"),
    ("2026-06-26", "心电图", "ecg", "心电图", 0, "", 0, 0, "watch", "",
     "窦性心动过缓伴不齐"),
    ("2026-06-26", "口腔", "oral", "口腔检查", 0, "", 0, 0, "watch", "",
     "牙结石 + 牙龈炎；智齿（无功能）"),
    ("2026-06-26", "耳鼻喉", "ent", "耳鼻喉", 0, "", 0, 0, "watch", "",
     "鼻中隔偏曲；扁桃体 I 度肥大（无症状可不处理）"),
    ("2026-06-26", "感染免疫", "hepatitis_b_sa", "乙肝表面抗原", 0, "", 0, 0, "normal", "",
     "阴性"),
    ("2026-06-26", "感染免疫", "hepatitis_b_sa_antibody", "乙肝表面抗体", 104, "IU/L",
     0, 0, "normal", "", "阳性，有保护性免疫力"),
]

# ================================================================
# 体检报告元信息
# ================================================================
EXAMS = [
    {"date": "2023-08-06", "hospital": "和祐国际医院体检中心",
     "conclusion": "肥胖（BMI 31.17）；血脂异常（TC/TG/LDL 偏高）；"
                  "高尿酸血症；脂肪肝 + 胆囊息肉；幽门螺杆菌抗体阳性；"
                  "血小板偏高；窦性心动过缓 + 逆钟向转位",
     "key_findings": ["BMI 31.17 肥胖", "LDL-C 4.50", "尿酸 469",
                      "幽门螺杆菌抗体阳性", "血小板 409"],
     "source_ref": "贾虎-2023 体检报告"},
    {"date": "2024-09-08", "hospital": "和祐国际医院体检中心",
     "conclusion": "肥胖；血脂异常（TC/LDL 偏高）；高尿酸血症（临界）；"
                  "脂肪肝 + 胆囊息肉；幽门螺杆菌活动性感染（抗体 + C13 双阳）；"
                  "胃泌素17 偏高；血小板偏高",
     "key_findings": ["幽门螺杆菌 C13 阳性", "LDL-C 4.11", "尿酸 428.5",
                      "胃泌素17 10.63 偏高"],
     "source_ref": "贾虎-2024-09-体检报告.md"},
    {"date": "2025-08-05", "hospital": "和祐国际医院体检中心",
     "conclusion": "★ 正式诊断代谢综合征（TG 2.42 + HDL 0.95 + BMI 30.97 + 脂肪肝）；"
                  "胃镜病理确诊慢性萎缩性胃炎 HP+；"
                  "幽门螺杆菌 C13 阳性连续第 2 年；"
                  "心脏彩超示轻度二尖瓣/三尖瓣返流；头颅 MRI 部分空泡蝶鞍；"
                  "结肠镜完全正常",
     "key_findings": ["代谢综合征确诊", "慢性萎缩性胃炎 HP+（病理）",
                      "LDL-C 4.25", "尿酸 468.2", "HDL-C 0.95 四年最低",
                      "心率 57 次/分", "新发现二尖瓣/三尖瓣返流、空泡蝶鞍"],
     "source_ref": "贾虎-2025-08-体检报告.md"},
    {"date": "2026-06-26", "hospital": "和祐国际医院体检中心",
     "conclusion": "肥胖（BMI 31.1）；血脂异常；高尿酸血症（伴泌尿系结石史）；"
                  "脂肪肝 + 胆囊多发息肉样病变（最大 8mm 未增大）；"
                  "幽门螺杆菌 C13 阳性连续第 3 年；"
                  "新发现肺结节 2mm + 肺纤维灶、颈椎 5/6 椎间盘突出、牙结石牙龈炎；"
                  "★ 颈动脉与椎动脉超声正常",
     "key_findings": ["幽门螺杆菌连续 3 年未根治", "LDL-C 4.12 四年持续超标",
                      "尿酸 440.8", "新发现肺结节 2mm", "颈椎 5/6 突出",
                      "颈动脉超声正常（血管无斑块）"],
     "source_ref": "贾虎-2026-06-体检报告.md"},
]

# ================================================================
# 用药（当前状态：待启动的方案）
# ================================================================
MEDICATIONS = [
    {"name": "幽门螺杆菌根除方案（待启动）",
     "purpose": "根除幽门螺杆菌（连续 3 年 C13 阳性）+ 逆转萎缩性胃炎",
     "dose": "PPI 20mg bid + 枸橼酸铋钾 220mg bid + 阿莫西林 1.0g bid + "
             "第四种抗生素由医生按华南耐药谱选（优先呋喃唑酮/四环素替代克拉霉素）",
     "duration": "14 天，一天不能停",
     "status": "planned",
     "interaction": "四联期间绝对禁酒（抗生素+酒精有相互作用，影响 Hp 根除与胃黏膜愈合）",
     "precheck": "C13/C14 呼气试验（停 PPI ≥2 周、停抗生素和铋剂 ≥4 周）；"
                 "确认青霉素过敏史；记录既往抗生素暴露",
     "note": "方案来自中国幽门螺杆菌感染处理共识（2022）。"
             "★ 处方须由消化内科面诊后开具。根除后停药满 4 周复查呼气试验。"},
    {"name": "他汀（待评估）",
     "purpose": "LDL-C 四年持续超标 4.11-4.50，中危目标 <2.6 mmol/L",
     "dose": "由内分泌/心内科面诊后确定种类与剂量",
     "duration": "长期，需定期复查",
     "status": "planned",
     "interaction": "与其他药物的相互作用需药师核对",
     "precheck": "⚠️ 必须先查肝功能 + 肌酸激酶（CK）基线。"
                 "服药期间出现肌肉酸痛无力 → 立即就医查 CK（警惕横纹肌溶解）",
     "note": "启动前应先补测 ApoB、Lp(a)（一生一次）、OGTT+胰岛素释放，"
             "以确定按中危还是高危分层。"},
    {"name": "降尿酸药（暂不启动）",
     "purpose": "高尿酸血症 4 年超标（440.8），伴泌尿系结石史",
     "dose": "现阶段不启动 —— 2025 指南指征未达",
     "duration": "—",
     "status": "planned",
     "interaction": "—",
     "precheck": "⚠️ 若血尿酸复查 >480（他已合并肥胖+脂代谢异常，即达用药指征）"
                 "或出现痛风/尿酸结石：汉族人群用别嘌醇前必须查 HLA-B*5801"
                 "（阳性者严重过敏风险高），或直接选非布司他",
     "note": "目标 <420 μmol/L，伴合并症力争 <360。"},
]

# ================================================================
# 生活方式处方
# ================================================================
PRESCRIPTIONS = [
    {"dimension": "体重", "target": "6 个月减 5-7 kg 至 86-88 kg；12 个月减 9-10 kg 至 83-84 kg，BMI <28",
     "target_value": 86.0, "current_value": 93.2, "unit": "kg",
     "detail": "速度控制在每月 0.5-1.5 kg —— 太快（尤其饥饿性减重）会诱发痛风发作和胆结石。"
               "减重是唯一能同时改善血脂、TG、HDL、尿酸、脂肪肝、血糖、血压、血小板的干预",
     "skill_code": "metabolic_syndrome"},
    {"dimension": "腰围", "target": "先测出来；6 个月 <95 cm，12 个月 <90 cm",
     "target_value": 90.0, "current_value": 0.0, "unit": "cm",
     "detail": "★ 四年体检从未记录过腰围，这是最大的数据缺口。"
               "自测：晨起空腹、脐水平、自然呼气末。IDF 代谢综合征标准必需项（男 ≥90 cm）",
     "skill_code": "metabolic_syndrome"},
    {"dimension": "饮食", "target": "1800-1900 kcal/日；蛋白 90-112 g/日；纤维 25-30 g/日",
     "target_value": 1850.0, "current_value": 0.0, "unit": "kcal",
     "detail": "可溶性纤维 5-10 g/日（燕麦、豆类、魔芋，可再降 LDL 5-10%）；"
               "植物固醇 2 g/日；坚果 30 g/日（原味）；饱和脂肪 <7% 总能量；反式脂肪 0；"
               "深海鱼每周 2 次；零含糖饮料、零添加糖、零油炸；主食换全谷物杂豆；"
               "每餐先吃菜和蛋白、后吃主食",
     "skill_code": "food_therapy"},
    {"dimension": "酒精", "target": "戒酒 3 个月；之后每周 ≤2 次、每次 ≤1 个标准杯",
     "target_value": 0.0, "current_value": 2.0, "unit": "次/周",
     "detail": "酒对脂肪肝、TG、尿酸、Hp 胃黏膜四项全部负向 —— 一戒四利。"
               "应酬：优先清蒸白灼凉拌炖，避开红烧糖醋油炸；用白水/无糖苏打水代酒",
     "skill_code": "food_therapy"},
    {"dimension": "运动", "target": "有氧每周 150-300 min（心率 116-140）；抗阻每周 2-3 次",
     "target_value": 150.0, "current_value": 0.0, "unit": "分钟/周",
     "detail": "颈部训练每日 5-10 min（收下巴、颈深屈肌、肩胛稳定、胸椎伸展）；"
               "每日步数 8000-10000；每 30-45 分钟起身活动 2-3 分钟。"
               "❌避开跑步/跳绳/跳跃（93kg 冲击大）、大重量憋气/颈后推举/倒立（颈椎突出）、"
               "剧烈无氧力竭（尿酸高会诱发痛风）。首选游泳、快走、椭圆机、八段锦",
     "skill_code": "wellness_routine"},
    {"dimension": "睡眠", "target": "23:00 前入睡，7-8 小时；睡前 1 小时不看手机",
     "target_value": 7.5, "current_value": 0.0, "unit": "小时",
     "detail": "熬夜直接加重胰岛素抵抗和血脂异常，对 GTM 岗位的高压节奏尤其致命",
     "skill_code": "wellness_routine"},
    {"dimension": "烟", "target": "不吸烟（已达标）",
     "target_value": 0.0, "current_value": 0.0, "unit": "支/日",
     "detail": "✅ 保持；避免二手烟。这是他肺结节被评为「极低危」的关键原因",
     "skill_code": "lung_nodule"},
]


# ================================================================
# ★ 连续指标日志（2026-11-05 ~ 2026-12-01，近 4 周）
# ------------------------------------------------------------
# 用途：让「生活化四象限」和「小倍数图表」有真实数据可看。
#
# ★ 数值是按「贾虎」档案（男 1992 年生、173 cm、93.2 kg、久坐办公、
#   尿酸偏高）编的**示例序列**，用于演示趋势分析能力 ——
#   不是真实测量值，页面上标注为「示例数据」。
#   体重按安全速率（每周 0.5-1%）缓慢下行，符合指南的安全区间。
# ================================================================
METRIC_LOGS: list[dict[str, Any]] = [
    # ---- 体重：93.2 → 91.6（28 天，约 -0.4 kg/周 = 体重的 0.43%/周）----
    # ★ 刻意落在「安全区间 0.5-1%/周」内偏保守的一侧，
    #   这样四象限给出的判断是「速率达标」，示范正确路径。
    *[{"metric_key": "weight", "value": round(93.2 - i * 0.072, 2),
       "unit": "kg", "source": "manual",
       "note": "晨起空腹、如厕后"}
      for i in range(28)],
    # ---- 腰围：96 → 94 cm ----
    *[{"metric_key": "waist", "value": round(96 - i * 0.07, 1),
       "unit": "cm", "source": "manual", "note": "脐水平"}
      for i in range(0, 28, 3)],
    # ---- 睡眠时长：5.5-7.5 小时波动（工作日不足、周末补一点）----
    *[{"metric_key": "sleep_hours",
       "value": [6.5, 6.0, 5.5, 6.5, 7.0, 7.5, 7.0][i % 7],
       "unit": "h", "source": "manual", "note": ""}
      for i in range(28)],
    # ---- 入睡时间：23.5 - 24.8（偶尔熬夜）----
    *[{"metric_key": "bed_time",
       "value": [23.5, 24.0, 24.5, 23.5, 24.8, 23.5, 23.5][i % 7],
       "unit": "", "source": "manual", "note": ""}
      for i in range(0, 28, 2)],
    # ---- 步数：4200-11000（久坐办公的典型分布）----
    *[{"metric_key": "steps",
       "value": [5200, 4800, 4300, 7600, 6800, 10500, 6200][i % 7],
       "unit": "步", "source": "device", "note": ""}
      for i in range(28)],
    # ---- 运动时长：每周 2-3 次 ----
    *[{"metric_key": "exercise_min",
       "value": [0, 0, 45, 0, 0, 30, 0][i % 7],
       "unit": "min", "source": "manual", "note": "快走/游泳"}
      for i in range(28)],
    # ---- 饮水量：1500-2200 ml ----
    *[{"metric_key": "water_ml",
       "value": [2000, 1800, 1600, 2200, 1500, 2100, 1800][i % 7],
       "unit": "ml", "source": "manual", "note": ""}
      for i in range(28)],
    # ---- 钠摄入：4000-6500 mg（约 2-3.2 g 盐）----
    *[{"metric_key": "sodium_mg",
       "value": [5200, 4800, 6500, 5000, 4200, 6000, 5400][i % 7],
       "unit": "mg", "source": "manual", "note": ""}
      for i in range(28)],
    # ---- 收缩压：126-138 ----
    *[{"metric_key": "sbp",
       "value": [132, 128, 135, 130, 126, 138, 133][i % 7],
       "unit": "mmHg", "source": "manual", "note": "静坐 5 分钟后"}
      for i in range(0, 28, 2)],
    # ---- 情绪 1-5 分 ----
    *[{"metric_key": "mood",
       "value": [3, 3, 2, 3, 4, 4, 3][i % 7],
       "unit": "分", "source": "manual", "note": ""}
      for i in range(28)],
    # ---- 压力 0-3 分 ----
    *[{"metric_key": "stress",
       "value": [2, 3, 3, 2, 1, 2, 2][i % 7],
       "unit": "分", "source": "manual", "note": ""}
      for i in range(28)],
]


def _log_date(offset_days: int) -> str:
    """相对今天的日期（0 = 今天）。"""
    from datetime import date, timedelta
    return (date.today() - timedelta(days=offset_days)).isoformat()


def seed_metric_logs(member_id: int) -> int:
    """灌连续指标日志（幂等 —— 已存在同 key+日期就跳过）。"""
    have = {(str(l["metric_key"]), str(l["measured_at"])[:10])
            for l in store.list_metric_logs(member_id)}
    n = 0
    # 按 key 分组，每组按顺序往前铺日期（最后一条落在今天）
    by_key: dict[str, list[dict[str, Any]]] = {}
    for row in METRIC_LOGS:
        by_key.setdefault(row["metric_key"], []).append(row)
    for key, rows in by_key.items():
        n_rows = len(rows)
        for idx, row in enumerate(rows):
            day_offset = n_rows - 1 - idx
            d = _log_date(day_offset)
            if (key, d) in have:
                continue
            store.add_metric_log(member_id, {
                **row,
                "measured_at": d,
                "source": row.get("source", "manual"),
            })
            n += 1
    return n


def seed(reset: bool = False) -> dict[str, int]:
    db.migrate()
    if reset:
        for t in ("health_prescriptions", "health_tasks", "health_red_flags",
                  "health_medications", "health_plans", "health_chats",
                  "health_skills", "health_roles", "health_exams",
                  "health_metrics", "health_members"):
            try:
                db.execute(f"DELETE FROM {t}")
            except Exception:       # noqa: BLE001
                pass

    # 角色
    n_r = 0
    for r in K.ROLES:
        store.upsert_role(r)
        n_r += 1

    # skill
    n_s = 0
    for s in K.SKILLS:
        store.upsert_skill(s)
        n_s += 1

    # 红旗
    n_f = 0
    for rf in K.RED_FLAGS:
        store.upsert_red_flag(rf)
        n_f += 1

    # 成员
    n_m = 0
    existing = {m["name"] for m in store.list_members()}
    for m in MEMBERS:
        if m["name"] in existing:
            continue
        store.upsert_member(m)
        n_m += 1

    jia = next((m for m in store.list_members() if m["name"] == "贾虎"), None)
    if not jia:
        raise RuntimeError("贾虎档案没建起来")
    mid = int(jia["id"])

    # 指标
    n_met = 0
    have = {str(x["date"]) for x in store.list_metrics(mid)}
    for (d, cat, code, name, val, unit, lo, hi, flag, tv, note) in METRICS:
        if d in have:
            continue
        store.add_metric(mid, {
            "date": d, "category": cat, "code": code, "name": name,
            "value": val, "text_value": tv, "unit": unit,
            "ref_low": lo, "ref_high": hi, "flag": flag, "note": note,
            "source": "ima",
        })
        n_met += 1

    # 体检报告
    n_e = 0
    have_ex = {e["date"] for e in store.list_exams(mid)}
    for e in EXAMS:
        if e["date"] in have_ex:
            continue
        store.upsert_exam(mid, e)
        n_e += 1

    # 用药
    n_md = 0
    have_md = {m["name"] for m in store.list_medications(mid)}
    for m in MEDICATIONS:
        if m["name"] in have_md:
            continue
        store.upsert_medication(mid, m)
        n_md += 1

    # 生活方式处方
    n_p = 0
    have_rx = {p["dimension"] for p in store.list_prescriptions(mid)}
    for p in PRESCRIPTIONS:
        if p["dimension"] in have_rx:
            continue
        store.upsert_prescription(mid, p)
        n_p += 1

    # ★ 连续指标日志（体重/睡眠/步数/饮水/钠/血压/情绪…）
    n_log = seed_metric_logs(mid)

    return {"roles": n_r, "skills": n_s, "red_flags": n_f, "members": n_m,
            "metrics": n_met, "exams": n_e, "medications": n_md,
            "prescriptions": n_p, "metric_logs": n_log}


if __name__ == "__main__":
    reset = "--reset" in sys.argv
    r = seed(reset=reset)
    print(f"✅ 健康医疗初始化完成：{r}")
    members = store.list_members()
    print(f"   成员 {len(members)} 位 | 指标 {len(store.list_metrics(members[0]['id']))} 条 | "
          f"体检 {len(store.list_exams())} 次")
    print(f"   角色 {len(store.list_roles())} 个 | skill {len(store.list_skills())} 个 | "
          f"红旗 {len(store.list_red_flags())} 条")
    print(f"   连续记录 {len(store.list_metric_logs(members[0]['id']))} 条")
