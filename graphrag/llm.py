# -*- coding: utf-8 -*-
"""
大模型统一接口（配置驱动）
==========================
支持 provider: dashscope(百炼Qwen) / deepseek / openai / mock
配置方式：环境变量 或 config/llm_config.json
使用场景：演示环境走阿里云百炼 Qwen-Plus；本接口兼容 OpenAI 协议。

用户随后提供 API Key 后，只需填入 config/llm_config.json 即可真实生成。
"""
import json
import os
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG_PATH = os.path.join(ROOT, "config", "llm_config.json")

# 主流 OpenAI-兼容 provider 预设（换 Key 时只需指定 provider 即可自动补全 URL/模型）
PRESETS = {
    "dashscope":  {"model": "qwen-plus",     "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"},
    "deepseek":   {"model": "deepseek-chat", "base_url": "https://api.deepseek.com/v1/chat/completions"},
    "zhipu":      {"model": "glm-4-flash",   "base_url": "https://open.bigmodel.cn/api/paas/v4/chat/completions"},
    "moonshot":   {"model": "moonshot-v1-8k", "base_url": "https://api.moonshot.cn/v1/chat/completions"},
    "siliconflow": {"model": "Qwen/Qwen2.5-7B-Instruct", "base_url": "https://api.siliconflow.cn/v1/chat/completions"},
    "ark":        {"model": "doubao-seed-1-6-flash-250715", "base_url": "https://ark.cn-beijing.volces.com/api/v3/chat/completions"},
    "qianfan":    {"model": "ernie-speed-128k", "base_url": "https://qianfan.baidubce.com/v2/chat/completions"},
    "openai":     {"model": "gpt-4o-mini",   "base_url": "https://api.openai.com/v1/chat/completions"},
}

DEFAULT_CFG = {
    "provider": "dashscope",
    "model": PRESETS["dashscope"]["model"],
    "api_key": "",
    "base_url": PRESETS["dashscope"]["base_url"],
    "temperature": 0.2,
    "max_tokens": 1200,
}


def apply_preset(cfg):
    """若配置了 provider 且该 provider 有预设，自动补全 model/base_url（显式值优先）。"""
    p = PRESETS.get(cfg.get("provider"))
    if not p:
        return cfg
    cfg = dict(cfg)
    if not cfg.get("model") or cfg["model"] in [x["model"] for x in PRESETS.values()]:
        cfg["model"] = p["model"]
    if not cfg.get("base_url") or cfg["base_url"] == DEFAULT_CFG["base_url"]:
        cfg["base_url"] = p["base_url"]
    return cfg


def load_config():
    cfg = dict(DEFAULT_CFG)
    if os.path.exists(CFG_PATH):
        with open(CFG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    # 环境变量优先（便于不落盘 Key）
    if os.environ.get("LLM_API_KEY"):
        cfg["api_key"] = os.environ["LLM_API_KEY"]
    if os.environ.get("LLM_PROVIDER"):
        cfg["provider"] = os.environ["LLM_PROVIDER"]
    if os.environ.get("LLM_MODEL"):
        cfg["model"] = os.environ["LLM_MODEL"]
    if os.environ.get("LLM_BASE_URL"):
        cfg["base_url"] = os.environ["LLM_BASE_URL"]
    return apply_preset(cfg)


def save_config(cfg):
    os.makedirs(os.path.dirname(CFG_PATH), exist_ok=True)
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


class LLM:
    def __init__(self, cfg=None):
        self.cfg = cfg or load_config()
        self.available = bool(self.cfg.get("api_key"))

    def chat(self, system, user, temperature=None, max_tokens=None):
        """返回 (answer, meta)。无 Key 时返回 None，由上层降级。"""
        if not self.available:
            return None, {"mode": "mock", "reason": "未配置 API Key"}
        cfg = self.cfg
        payload = {
            "model": cfg["model"],
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature if temperature is not None else cfg.get("temperature", 0.2),
            "max_tokens": max_tokens or cfg.get("max_tokens", 1200),
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            cfg["base_url"], data=data,
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + cfg["api_key"]},
            method="POST")
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                r = json.loads(resp.read().decode("utf-8"))
            answer = r["choices"][0]["message"]["content"]
            return answer, {"mode": "llm", "provider": cfg["provider"], "model": cfg["model"],
                            "usage": r.get("usage", {})}
        except Exception as e:
            return None, {"mode": "error", "reason": str(e)[:300]}

    def test_connection(self):
        """连通性自测：返回 (ok, message)，消息中不含 Key。"""
        if not self.available:
            return False, "未配置 API Key"
        ans, meta = self.chat("你是测试助手。", "只回复两个字：可用", max_tokens=10)
        if ans:
            return True, "连接成功（%s / %s）：%s" % (
                self.cfg.get("provider"), self.cfg.get("model"), ans.strip()[:30])
        return False, "连接失败：%s" % meta.get("reason", "未知错误")


SYSTEM_PROMPT = """你是“中国非物质文化遗产知识问答助手”，基于给定的【图谱证据】回答用户问题。
严格要求：
1. 只能依据【图谱证据】中的事实作答，不得编造证据之外的内容。
2. 每个关键结论后用 [证据n] 标注来源编号，标注要贴近对应事实。
3. 若证据不足以回答，明确回复“根据现有图谱证据无法确定”，不要臆测。
4. 信息要完整、具体：充分利用证据中的项目名称、编号、类别、批次、申报地区、保护单位、关联关系与简介等关键事实，不要只答一句；当证据包含多条事实时应分点组织，让用户获得实质信息。
5. 使用中文，专业、清晰；不要输出证据之外的内容或套话。"""

def mask_key(k):
    if not k:
        return "(空)"
    return k[:6] + "****" + k[-4:] if len(k) > 12 else "****"


if __name__ == "__main__":
    import sys
    args = sys.argv[1:]
    cfg = load_config()
    if args and args[0] == "--probe" and len(args) >= 2:
        # 探测任意 Key：遍历预设，找出可用平台，不写入任何文件
        key = args[1]
        print("探测 Key:", mask_key(key))
        for name, p in PRESETS.items():
            c = {"provider": name, "model": p["model"], "base_url": p["base_url"],
                 "api_key": key, "temperature": 0, "max_tokens": 10}
            ok, msg = LLM(c).test_connection()
            print("  %-12s %s" % (name, "✓ " + msg if ok else "✗ " + msg[:80]))
    elif args and args[0] == "--test":
        ok, msg = LLM(cfg).test_connection()
        print("配置:", {k: v for k, v in cfg.items() if k != "api_key"}, "key:", mask_key(cfg.get("api_key")))
        print("自测:", "✓ " + msg if ok else "✗ " + msg)
    else:
        print("当前LLM配置:", {k: v for k, v in cfg.items() if k != "api_key"},
              "api_key:", mask_key(cfg.get("api_key")))
        print("用法: python graphrag/llm.py --test   # 测试当前配置")
        print("      python graphrag/llm.py --probe <KEY>   # 探测Key所属平台(不落盘)")
