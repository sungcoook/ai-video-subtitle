"""
llm/vllm_client.py
==================
vLLM OpenAI 호환 엔드포인트 async 클라이언트.

특징:
  - openai.AsyncOpenAI 사용 (base_url=vLLM 서버, api_key="EMPTY")
  - achat()        : 단일 요청 async
  - achat_many()   : 다수 요청 병렬 async (Semaphore로 동시 수 제한)
  - chat()         : 동기 래퍼 (asyncio.run / 기존 루프 호환)
  - 결과 순서 보장 (gather + enumerate)
  - 타임아웃·오류 발생 시 error 필드 채워서 반환 (예외 전파 없음)

사용법 (동기):
    from llm.vllm_client import VllmClient, LLMMessage
    client = VllmClient()
    resp = client.chat([
        LLMMessage(role="system", content="당신은 강의 분석 전문가입니다."),
        LLMMessage(role="user", content="다음 텍스트를 요약하세요: ..."),
    ])
    print(resp.content)

사용법 (async 병렬):
    import asyncio
    async def run():
        client = VllmClient()
        responses = await client.achat_many([msgs1, msgs2, msgs3])
    asyncio.run(run())

의존:
    openai>=1.30 (pip install openai)
    config.settings - settings
    utils.logger    - get_logger
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from config.settings import settings
from utils.logger import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# 데이터 클래스
# ---------------------------------------------------------------------------

@dataclass
class LLMMessage:
    """
    단일 메시지 (OpenAI Chat Completions 포맷).

    Attributes:
        role:    "system" | "user" | "assistant"
        content: 메시지 내용
    """
    role: str
    content: str

    def to_dict(self) -> Dict[str, str]:
        return {"role": self.role, "content": self.content}


@dataclass
class LLMResponse:
    """
    LLM 응답 결과.

    Attributes:
        content:  모델 응답 텍스트 (오류 시 빈 문자열)
        model:    실제 응답한 모델명
        usage:    토큰 사용량 dict (prompt_tokens, completion_tokens, total_tokens)
        error:    오류 메시지. 정상이면 None
        index:    achat_many 호출 시 입력 순서 인덱스 (단일 호출은 0)
    """
    content: str = ""
    model: str = ""
    usage: Dict[str, int] = field(default_factory=dict)
    error: Optional[str] = None
    index: int = 0

    @property
    def is_ok(self) -> bool:
        return self.error is None and bool(self.content)


# ---------------------------------------------------------------------------
# 클라이언트
# ---------------------------------------------------------------------------

class VllmClient:
    """
    vLLM OpenAI 호환 엔드포인트 클라이언트.

    Attributes:
        server_url (str):      vLLM 서버 베이스 URL (OpenAI 호환 /v1 포함)
        model (str):           모델명
        temperature (float):   생성 온도
        max_tokens (int):      최대 생성 토큰 수
        timeout (int):         단일 요청 타임아웃 (초)
        max_concurrent (int):  achat_many 최대 동시 요청 수
    """

    def __init__(
        self,
        server_url: Optional[str] = None,
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        timeout: Optional[int] = None,
        max_concurrent: Optional[int] = None,
    ):
        self.server_url = (server_url or settings.vllm_server_url).rstrip("/")
        self.model = model or settings.vllm_model
        self.temperature = temperature if temperature is not None else settings.vllm_temperature
        self.max_tokens = max_tokens or settings.vllm_max_tokens
        self.timeout = timeout or settings.vllm_timeout
        self.max_concurrent = max_concurrent or settings.vllm_max_concurrent

        logger.info(
            f"VllmClient 초기화: url={self.server_url} model={self.model} "
            f"temp={self.temperature} max_tokens={self.max_tokens} "
            f"timeout={self.timeout}s max_concurrent={self.max_concurrent}"
        )

    # ------------------------------------------------------------------
    # 동기 인터페이스
    # ------------------------------------------------------------------

    def chat(self, messages: List[LLMMessage]) -> LLMResponse:
        """
        단일 요청 동기 래퍼.
        이미 이벤트 루프가 실행 중이면 새 스레드에서 실행.
        """
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            # Jupyter / 비동기 컨텍스트 대응
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(asyncio.run, self.achat(messages))
                return future.result()
        else:
            return asyncio.run(self.achat(messages))

    # ------------------------------------------------------------------
    # 비동기 단일 요청
    # ------------------------------------------------------------------

    async def achat(
        self,
        messages: List[LLMMessage],
        index: int = 0,
    ) -> LLMResponse:
        """
        단일 요청 async.

        Args:
            messages: LLMMessage 목록 (system + user 순서)
            index:    achat_many에서 순서 추적용 (직접 호출 시 무시)

        Returns:
            LLMResponse - 오류 시 error 필드 채워서 반환 (예외 없음)
        """
        from openai import AsyncOpenAI, APITimeoutError, APIError

        client = AsyncOpenAI(
            base_url=self.server_url,
            api_key="EMPTY",           # vLLM은 인증 불필요
            timeout=float(self.timeout),
        )

        payload = self._build_payload(messages)

        try:
            logger.debug(
                f"LLM 요청 [idx={index}]: model={self.model} "
                f"messages={len(messages)} max_tokens={self.max_tokens}"
            )

            response = await client.chat.completions.create(**payload)

            choice = response.choices[0]
            content = choice.message.content or ""
            finish_reason = getattr(choice, "finish_reason", None)
            usage = {}
            if response.usage:
                usage = {
                    "prompt_tokens": response.usage.prompt_tokens,
                    "completion_tokens": response.usage.completion_tokens,
                    "total_tokens": response.usage.total_tokens,
                }

            logger.debug(
                f"LLM 응답 [idx={index}]: {len(content)}chars "
                f"finish={finish_reason} tokens={usage.get('total_tokens', '?')}"
            )

            # 빈 응답 진단 로깅 (A1): error=None 인데 content 비었을 때 원인 추적
            err: Optional[str] = None
            if not content:
                err = f"빈 응답 (finish_reason={finish_reason})"
                logger.warning(
                    f"LLM 빈 응답 [idx={index}]: finish_reason={finish_reason} "
                    f"prompt_tokens={usage.get('prompt_tokens')} "
                    f"completion_tokens={usage.get('completion_tokens')} "
                    f"max_tokens_req={self.max_tokens}"
                )

            return LLMResponse(
                content=content,
                model=response.model,
                usage=usage,
                error=err,
                index=index,
            )

        except APITimeoutError as e:
            msg = f"LLM 타임아웃 [idx={index}]: {self.timeout}s 초과"
            logger.error(msg)
            return LLMResponse(error=msg, index=index)

        except APIError as e:
            msg = f"LLM API 오류 [idx={index}]: {type(e).__name__} - {e}"
            logger.error(msg)
            return LLMResponse(error=msg, index=index)

        except Exception as e:
            msg = f"LLM 예상치 못한 오류 [idx={index}]: {type(e).__name__} - {e}"
            logger.error(msg)
            return LLMResponse(error=msg, index=index)

        finally:
            await client.close()

    # ------------------------------------------------------------------
    # 비동기 병렬 요청
    # ------------------------------------------------------------------

    async def achat_many(
        self,
        prompts: List[List[LLMMessage]],
        max_concurrent: Optional[int] = None,
    ) -> List[LLMResponse]:
        """
        다수 요청을 병렬로 처리한다. 결과 순서는 입력 순서와 동일.

        Args:
            prompts:        LLMMessage 목록의 목록 (각 원소가 하나의 요청)
            max_concurrent: 동시 요청 수 제한. None이면 self.max_concurrent

        Returns:
            List[LLMResponse] - 입력 순서 보장, 오류 항목은 error 필드 채워짐
        """
        if not prompts:
            return []

        concurrency = max_concurrent or self.max_concurrent
        semaphore = asyncio.Semaphore(concurrency)

        logger.info(
            f"LLM 병렬 요청: {len(prompts)}개 / max_concurrent={concurrency}"
        )

        async def _guarded(messages: List[LLMMessage], idx: int) -> LLMResponse:
            async with semaphore:
                return await self.achat(messages, index=idx)

        tasks = [_guarded(msgs, i) for i, msgs in enumerate(prompts)]
        responses: List[LLMResponse] = await asyncio.gather(*tasks)

        # 결과를 index 순으로 정렬 (gather는 순서 보장하지만 방어적으로)
        responses = sorted(responses, key=lambda r: r.index)

        ok_count = sum(1 for r in responses if r.is_ok)
        logger.info(
            f"LLM 병렬 완료: {ok_count}/{len(responses)}개 성공"
        )
        return responses

    # ------------------------------------------------------------------
    # 내부
    # ------------------------------------------------------------------

    def _build_payload(self, messages: List[LLMMessage]) -> Dict[str, Any]:
        """OpenAI chat.completions.create 파라미터 dict 생성."""
        return {
            "model": self.model,
            "messages": [m.to_dict() for m in messages],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
