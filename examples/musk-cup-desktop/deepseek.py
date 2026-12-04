"""Text-only, user-initiated DeepSeek requests."""
import json
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

DEFAULT_MODEL = "deepseek-flash"
ENDPOINT = "https://api.deepseek.com/chat/completions"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def ask(text: str, key: str, model: str) -> str:
    payload = {
        "model": model,
        "thinking": {"type": "disabled"},
        "max_tokens": 600,
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是中文题目解析助手。先给答案，再简述依据。"
                    "选择题请给出选项字母及内容。若题干或选项缺失，指出缺失处。"
                    "不确定时如实说明，勿编造出处。"
                ),
            },
            {"role": "user", "content": text},
        ],
    }
    request = Request(
        ENDPOINT, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        {"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=35) as response:
            data = json.load(response)
        choice = data["choices"][0]
        answer = choice["message"]["content"].strip()
        if not answer:
            raise ValueError("空回复")
        if choice.get("finish_reason") == "length":
            answer += "\n\n（输出达到长度上限）"
        return answer
    except HTTPError as exc:
        message = {
            400: "请求参数无效。",
            401: "API Key 无效，请检查设置。",
            402: "API 账户余额不足。",
            403: "API 请求被拒绝，请检查账户权限。",
            404: "API 地址或模型不可用，请检查模型名。",
            429: "API 请求频率过高，请稍后重试。",
        }.get(exc.code, "请稍后重试。")
        raise RuntimeError(f"DeepSeek HTTP {exc.code}。{message}") from None
    except (URLError, OSError):
        raise RuntimeError("连接 DeepSeek 失败或超时，请检查网络后重试。") from None
    except (ValueError, KeyError, IndexError, AttributeError, TypeError):
        raise RuntimeError("DeepSeek 没有返回可显示的答案，请重试。") from None
