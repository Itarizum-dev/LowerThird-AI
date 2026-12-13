"""facilitator-ai メインエントリポイント

起動前提:
  - 設定したSTTサーバーが利用可能
  - VoiceVox エンジンが http://localhost:50021 で稼働中
  - OpenAI互換LLM API が LLM_API_BASE で稼働中
"""

import sys
import time
import logging
import threading
import signal
from datetime import datetime

from .config import (
    SAMPLE_RATE,
    VAD_ENABLED,
    SESSION_CONTEXT_LINES,
    VOICEVOX_SPEAKER,
    VOICEVOX_SPEED,
    MAX_SPOKEN_TOKENS,
    ANALYSIS_ENABLED,
    AUTO_SUMMARY_ENABLED,
    ANALYSIS_INTERVAL,
    ANALYSIS_MIN_NEW_LINES,
    PERSONA_ENABLED,
    PERSONA_INTERVAL,
    PERSONA_FIRST_DELAY,
    PERSONA_MIN_NEW_LINES,
    SILENCE_TRIGGER_ENABLED,
    SILENCE_TRIGGER_SECONDS,
    TTS_BATCH_SIZE,
    TTS_ENABLED,
    AGENDA_FILE,
    TIMEKEEPER_ENABLED,
    PROACTIVE_LEVEL,
    MEETING_TOTAL_MIN,
    TIMEKEEPER_ITEM_WARN_SEC,
    TIMEKEEPER_MEETING_WARN_SEC,
    TIMEKEEPER_OVERRUN_RATIO,
    TIMEKEEPER_OVERRUN_MIN_SEC,
    TIMEKEEPER_TICK_SEC,
    PROACTIVE_GAP_SEC,
    PROACTIVE_COOLDOWN_SEC,
    PROACTIVE_MAX_HOLD_SEC,
    SUMMARY_DIR,
    SUMMARY_PROMPT,
    TRANSLATE_ENABLED,
)
from .meeting.agenda import AgendaManager
from .meeting.timekeeper import TimeKeeper
from .meeting.proactive import (
    VoiceGate,
    normalize_level,
    voice_allowed,
    move_voice_allowed,
    build_phrase,
)
from .audio.audio_capture import AudioCapture
from .audio.stt_transcriber import STTTranscriber
from .clients.qwen_client import QwenClient
from .clients.translate_client import Translator
from .clients.voicevox_client import VoiceVoxClient, TtsPlayer
from .key_trigger import KeyTrigger
from .events import EventSink, NullEventSink
from .meeting.session_manager import (
    SessionStore,
    create_session,
    extract_user_texts,
)
from .meeting.analysis import MeetingAnalysis
from .meeting.personas import PERSONAS, roster as persona_roster
from .meeting.prompts import (
    SYSTEM_PROMPT,
    SYSTEM_PROMPT_FOCUSED,
    SYSTEM_PROMPT_CHAT,
    build_facilitation_prompt,
    build_question_prompt,
)
from .meeting.summary import SummaryWriter
from .audio.speech_input import SpeechInput

# 既存の外部利用者・テスト向けに旧シンボルを残す。
_extract_user_texts = extract_user_texts

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)
class FacilitatorAI:
    def __init__(self, events: "EventSink | None" = None, agenda_file: str = ""):
        self.events = events or NullEventSink()
        self.audio = AudioCapture(sample_rate=SAMPLE_RATE)
        self.transcriber = STTTranscriber(record_session=False, log_prefix="STT", utterance_mode=VAD_ENABLED)
        self.ptt_transcriber = STTTranscriber(record_session=False, log_prefix="STT/PTT", utterance_mode=VAD_ENABLED)
        self.llm = QwenClient()
        self.tts = VoiceVoxClient(speaker=VOICEVOX_SPEAKER, speed=VOICEVOX_SPEED)
        self._tts_player = TtsPlayer(self.tts)
        # TTS無効時（VoiceVox未用意/サーバ移設中）は音声を出さず、UI表示だけで動作する
        self._tts_enabled = TTS_ENABLED
        self.trigger = KeyTrigger()
        self._agenda = AgendaManager.from_file(agenda_file or AGENDA_FILE)

        # タイムキーパー（気配りタイムキーパー）: アジェンダ＋時間配分から構築。
        # active でないとき（配分が無い等）はループを起動せず、何も表示・発話しない。
        # 全体時間はアジェンダファイルの「全体 N分」行を優先し、無ければ .env の MEETING_TOTAL_MIN
        meeting_total_min = self._agenda.total_minutes or MEETING_TOTAL_MIN
        self._timekeeper = TimeKeeper(
            items=self._agenda.items,
            minutes=self._agenda.minutes,
            total_minutes=meeting_total_min,
            item_warn_sec=TIMEKEEPER_ITEM_WARN_SEC,
            meeting_warn_sec=TIMEKEEPER_MEETING_WARN_SEC,
            overrun_ratio=TIMEKEEPER_OVERRUN_RATIO,
            overrun_min_sec=TIMEKEEPER_OVERRUN_MIN_SEC,
        )
        # 能動音声の間合い・声の予算（タイムキーパーと沈黙トリガーで共有）
        self._voice_gate = VoiceGate(
            gap_sec=PROACTIVE_GAP_SEC,
            cooldown_sec=PROACTIVE_COOLDOWN_SEC,
            max_hold_sec=PROACTIVE_MAX_HOLD_SEC,
        )
        self._proactive_level = normalize_level(PROACTIVE_LEVEL)
        self._timekeeper_thread: threading.Thread | None = None
        self._announcing = threading.Event()  # 能動音声の再生中ガード

        session_path, self._session_id = create_session()
        self.session = SessionStore(session_path)
        self._summary_writer = SummaryWriter(SUMMARY_DIR)
        self._is_running = False
        # set=応答生成/再生中。トリガースレッド上で set してからワーカーを起動するので
        # 二重トリガーで応答が並走することはない。
        self._speaking = threading.Event()
        self._response_thread: threading.Thread | None = None
        self._response_conversation_turn: int | None = None
        self._conversation_turn = 0
        self._conversation_answer = ""
        self._conversation_history: list[dict] = []
        self._conversation_lock = threading.Lock()

        # バックグラウンド解析（会議の要約・アクション・進行提案）用の状態
        self._manual_summary_lock = threading.Lock()
        self._translator = Translator() if TRANSLATE_ENABLED else None
        self._last_summary: dict | None = None
        self._translate_lock = threading.Lock()
        self._analysis_thread: threading.Thread | None = None
        self._new_lines = 0  # 前回の解析以降に増えた発話行数
        # 立場別のAI（吹き出し）は解析とは独立した間隔で回すので専用カウンタを持つ
        self._persona_thread: threading.Thread | None = None
        self._persona_new_lines = 0
        self._meeting_analysis = MeetingAnalysis(
            self.llm, self._agenda,
            auto_summary=AUTO_SUMMARY_ENABLED, personas_enabled=PERSONA_ENABLED,
        )
        self._started_at = time.time()  # 経過時間表示用（UI status）
        # 沈黙検知用: 最後に発話セグメントを受信した時刻・最後に進行提案を発火した時刻
        self._last_transcript_at: float = time.time()
        self._last_silence_trigger_at: float = 0.0
        self._announced_move_keys: set[str] = set()
        # ストップ要求（LLMループを抜けさせる）
        self._stop_requested = threading.Event()
        self._speech_input = SpeechInput(
            self.audio, self.transcriber, self.ptt_transcriber, self.session,
            events=self.events, on_transcript=self._on_transcript_segment,
            on_question=self._on_question, say=self._say_async,
            is_speaking=lambda: self.is_speaking,
        )

        logger.info(f"セッション開始: {self._session_id}")

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def is_speaking(self) -> bool:
        return self._speaking.is_set() or self._speech_input.question_busy

    @property
    def elapsed_seconds(self) -> float:
        return time.time() - self._started_at

    def _read_context(self) -> str:
        """LLMへ渡す直近の会議記録を読む。"""
        return self.session.read_last_lines(n=SESSION_CONTEXT_LINES)

    def _append_session(self, text: str, speaker: str) -> None:
        """セッションへ追記する共通入口。"""
        self.session.append(text, speaker=speaker)

    def toggle_mute(self) -> bool:
        """文字起こしへの送信を一時停止/再開する。新しいミュート状態を返す。"""
        muted = self._speech_input.toggle_mute()
        if muted:
            self._voice_gate.note_dismissed(time.time())
        return muted

    @property
    def is_muted(self) -> bool:
        return self._speech_input.is_muted

    def _say_async(self, text: str) -> None:
        """短い定型メッセージの読み上げ。TTS無効時はログのみで音を出さない。"""
        if self._tts_enabled:
            self.tts.speak_async(text)
        else:
            logger.info("[TTS無効] 読み上げスキップ: %s", text)

    def _on_transcript_segment(self, text: str):
        """通常・PTTの確定発話を記録し、解析と画面へ反映する。"""
        self._append_session(text, speaker="user")
        self._new_lines += 1
        self._persona_new_lines += 1
        self._last_transcript_at = time.time()
        ts = datetime.now().strftime("%H:%M:%S")
        self.events.on_transcript(text, ts)

    def request_manual_summary(self):
        """UIをブロックせず、明示操作時だけ3点まとめを生成する。"""
        if not self._manual_summary_lock.acquire(blocking=False):
            return
        threading.Thread(target=self._manual_summary_worker, daemon=True).start()

    def _manual_summary_worker(self):
        from .meeting.manual_summary import generate
        try:
            generate(self.session.read().splitlines(), self.llm, self._emit_manual_summary, SUMMARY_PROMPT)
        finally:
            self._manual_summary_lock.release()

    def _emit_manual_summary(self, data: dict):
        # 英訳ボタン用に最新の完成まとめを保持する
        self._last_summary = data if data.get("state") == "done" else None
        self.events.on_manual_summary(data)

    def request_summary_translation(self):
        """直近のまとめを英訳する（「英訳」ボタン）。"""
        if not self._translator or not self._last_summary:
            return
        if not self._translate_lock.acquire(blocking=False):
            return
        threading.Thread(target=self._summary_translation_worker, args=(self._last_summary,), daemon=True).start()

    def _summary_translation_worker(self, summary: dict):
        from concurrent.futures import ThreadPoolExecutor
        try:
            fields = ("title", "detail", "evidence", "next_step")
            texts = [summary.get("heading", ""), summary.get("lead", "")]
            for p in summary.get("points", []):
                texts += [p.get(f, "") for f in fields]
            with ThreadPoolExecutor(max_workers=4) as pool:
                en = list(pool.map(lambda t: self._translator.translate(t) or "", texts))
            if not any(en):
                self.events.on_summary_translation({"failed": True})
                return
            it = iter(en[2:])
            points = [{f: next(it) for f in fields} for _ in summary.get("points", [])]
            self.events.on_summary_translation({"heading": en[0], "lead": en[1], "points": points})
        except Exception as e:
            logger.error("[Translate] まとめの英訳エラー: %s", e)
        finally:
            self._translate_lock.release()

    def _translate_personas(self, opinions: list):
        """コメントの英訳を後追いで通知する（日本語の表示は待たせない）。"""
        for o in opinions:
            en = self._translator.translate(o["text"])
            if en:
                self.events.on_translation(o["id"], o["text"], en)

    def _persona_loop(self):
        """立場の違うAIに、同じ議論への一言をそれぞれ言わせる。

        解析ループとは独立した間隔・カウンタで回す（表示専用で、音声には載せない）。
        発話中(_speaking)は読み上げとLLMが競合しないようスキップする。
        """
        # 名簿の全員が「居る」ことは最初から見せる（中身は空＝考え中として描画される）
        self.events.on_personas(persona_roster())
        last_run = 0.0
        while self._is_running:
            # 5秒刻みで様子を見る。初回だけは PERSONA_FIRST_DELAY で早めに顔を出させ、
            # 45秒待たないと1人も喋らない、という状態を避ける。
            time.sleep(5)
            if not self._is_running:
                break
            if self._speaking.is_set():
                continue
            due = PERSONA_FIRST_DELAY if not self._meeting_analysis.personas else PERSONA_INTERVAL
            if time.time() - last_run < due:
                continue
            need = 2 if not self._meeting_analysis.personas else PERSONA_MIN_NEW_LINES
            if self._persona_new_lines < need:
                continue

            context = self._read_context()
            if not context.strip():
                continue

            last_run = time.time()
            self._persona_new_lines = 0
            try:
                opinions = self._meeting_analysis.update_personas(context)
                if not opinions:
                    continue
                self.events.on_personas(opinions)
                if self._translator:
                    threading.Thread(target=self._translate_personas, args=(opinions,), daemon=True).start()
                logger.info(
                    "[Personas] %s",
                    " / ".join(f'{o["name"]}:{o["text"][:20]}' for o in opinions),
                )
            except Exception as e:
                logger.error(f"[Personas] 生成エラー: {e}")

    def _analysis_loop(self):
        """一定間隔で発話記録を解析し、下バー用の要点(JSON)をUIへ通知する。

        - ステートフル: 会議解析の前回状態から差分更新する
        - 発話中(_speaking)は読み上げ応答とLLMが競合しないようスキップする
        - 沈黙検知: SILENCE_TRIGGER_SECONDS 秒間発話が無ければ進行提案を短く出す
        """
        while self._is_running:
            time.sleep(ANALYSIS_INTERVAL)
            if not self._is_running:
                break

            # ③ 沈黙検知: 一定時間発話が無く、進行提案がある場合に交通整理する
            # 能動音声の予算(_voice_gate)をタイムキーパーと共有し、合算で喋りすぎないようにする。
            if self._maybe_announce_facilitation_move(time.time()):
                continue

            if self._speaking.is_set():
                continue
            if self._new_lines < ANALYSIS_MIN_NEW_LINES:
                continue

            context = self._read_context()
            if not context.strip():
                continue

            self._new_lines = 0
            try:
                data = self._meeting_analysis.update(context)
                self._prune_announced_moves(data.get("facilitation_moves", []))
                self.events.on_analysis(data)
                moves = data.get("facilitation_moves", [])
                logger.info(
                    "[Analysis] summary=%s / actions=%d / moves=%d%s",
                    data["summary"][:40],
                    len(data["action_items"]),
                    len(moves),
                    f" first={moves[0].get('phrase', '')[:60]}" if moves else "",
                )
                self._maybe_announce_facilitation_move(time.time(), require_idle_timeout=False)
            except Exception as e:
                logger.error(f"[Analysis] 解析エラー: {e}")

            if not AUTO_SUMMARY_ENABLED:
                continue

            # アジェンダ現在地推定 or トピック自動抽出（排他）
            agenda_text = self._agenda.format_for_prompt()
            if agenda_text and not self._speaking.is_set():
                try:
                    item, notes = self._meeting_analysis.track_agenda(agenda_text, context)
                    if item:
                        if item in self._agenda.items:
                            self._timekeeper.set_current_item(item)
                        self.events.on_agenda_item(item)
                        self.events.on_agenda_notes(item, notes)
                        logger.info("[Agenda] 現在地=%s / 論点=%d件", item[:30], len(notes))
                except Exception as e:
                    logger.error(f"[Agenda] 現在地推定エラー: {e}")
            elif (
                self._agenda.is_empty()
                and not self._speaking.is_set()
            ):
                try:
                    topics = self._meeting_analysis.extract_topics(context, time.time())
                    if topics is not None:
                        self.events.on_topics_updated(topics)
                        logger.info("[Topics] %d件抽出", len(topics))
                except Exception as e:
                    logger.error("[Topics] 抽出エラー: %s", e)

    def _on_trigger(self, question: str | None = None):
        """トリガーキーが押されたときにLLM応答を生成・再生する。

        question: 応答で取り上げる特定の問い。
                  Noneの場合は通常の全体ファシリエイト。
        """
        if self.is_speaking:
            logger.info("[Trigger] 再生中のためスキップ")
            return

        logger.info("[Trigger] AI応答を生成中... question=%s", question)
        context = self._read_context()

        if not context.strip():
            logger.info("[Trigger] セッションにまだ発話がありません")
            self._say_async("まだ発話が記録されていません。")
            return

        prompt_body, system = build_facilitation_prompt(
            context=context,
            analysis=self._meeting_analysis.analysis,
            question=question,
        )

        # ワーカー起動前にリセット・ガード設定
        self._stop_requested.clear()
        if self._tts_enabled:
            self._tts_player.reset()
        self._speaking.set()
        self.events.on_state("thinking")

        self._response_conversation_turn = None
        self._response_thread = threading.Thread(target=self._stream_response, args=(prompt_body, system), daemon=True)
        self._response_thread.start()

    def _stream_response(self, prompt_body: str, system: str, conversation_turn: int | None = None) -> None:
        """LLMストリームをTTSに流し、完了を通知する。

        呼び出し前に _speaking.set() / on_state("thinking") 済みであること。
        """
        response_parts: list[str] = []
        failed = False
        failure_message = "返答を生成できませんでした。もう一度お試しください。"
        try:
            batch_size = TTS_BATCH_SIZE  # 0=全文, 1=1文ずつ, N=Nまとめ
            buf: list[str] = []
            first_enqueue = True

            def _flush(force: bool = False) -> None:
                nonlocal first_enqueue
                if not buf:
                    return
                if not force:
                    if batch_size == 0:
                        return  # 全文モード: ループ終了後のみ送信
                    if len(buf) < batch_size:
                        return  # バッチモード: 指定文数に達するまで待つ
                if first_enqueue:
                    self.events.on_state("speaking")
                    first_enqueue = False
                if self._tts_enabled:
                    self._tts_player.enqueue("".join(buf))
                buf.clear()

            for sentence in self.llm.complete_stream(
                prompt=prompt_body,
                system_prompt=system,
                max_tokens=MAX_SPOKEN_TOKENS,
                raise_errors=True,
                stop_event=self._stop_requested,
            ):
                # 中断時の本文スナップショットと通知を一緒に確定する。
                with self._conversation_lock:
                    if self._stop_requested.is_set():
                        break
                    response_parts.append(sentence)
                    if conversation_turn is not None and conversation_turn == self._conversation_turn:
                        self._conversation_answer = "".join(response_parts)
                        self.events.on_conversation({
                            "turn": conversation_turn, "state": "speaking", "text": self._conversation_answer,
                        })
                self.events.on_ai_sentence(sentence)
                buf.append(sentence)
                _flush()  # batch_size==0 のときは溜まるだけ

            # ループ終了後: 残バッファを送信（停止中はスキップ）
            if not self._stop_requested.is_set():
                _flush(force=True)

            if self._tts_enabled:
                self._tts_player.drain()

            if not response_parts and not self._stop_requested.is_set():
                failed = True
                logger.warning("[AI] 応答が生成されませんでした")
                if self._tts_enabled:
                    self._tts_player.enqueue("応答を生成できませんでした。")
                    self._tts_player.drain()
        except Exception:
            failed = True
            logger.exception("[AI] 応答の処理に失敗しました")
            if self._tts_enabled:
                self._tts_player.interrupt()
                self._tts_player.drain()
        finally:
            if response_parts:
                full_text = "".join(response_parts)
                try:
                    self._append_session(full_text, speaker="AI")
                except OSError:
                    failed = True
                    failure_message = "議事録への保存に失敗しました。会話パネルの返答は保持しています。"
                    logger.exception("[AI] 議事録への保存に失敗しました")
                self.events.on_ai_done(full_text)
                logger.info("[AI] %s...", full_text[:100])
            if conversation_turn is not None:
                text = "".join(response_parts)
                interrupted = self._stop_requested.is_set()
                state = "interrupted" if interrupted else "error" if failed else "done"
                history_text = text + (" [中断]" if interrupted else " [応答失敗]" if failed else "")
                self._conversation_history.append({"role": "assistant", "content": history_text})
                self._conversation_history = self._conversation_history[-20:]
                with self._conversation_lock:
                    if conversation_turn == self._conversation_turn:
                        self.events.on_conversation({
                            "turn": conversation_turn, "state": state, "text": text,
                            "message": failure_message if failed else "",
                        })
            # AI発話終了をタイムスタンプに反映（沈黙タイマーのリセット）
            self._last_transcript_at = time.time()
            self._speaking.clear()
            self.events.on_state("idle")

    def trigger_ai(self):
        """手動のファシリテーション応答を呼び出す公開トリガー。"""
        self._on_trigger()

    def trigger_ai_with_question(self, question: str):
        """特定の問いに集中した応答を呼び出す公開トリガー。"""
        self._on_trigger(question=question)

    def _move_key(self, move: dict) -> str:
        return f"move:{move.get('type', '')}:{move.get('phrase', '')}"

    def _select_facilitation_move(self) -> tuple[str, dict | None]:
        """現在の司会レベルで音声化できる未発話の進行提案を1件選ぶ。"""
        moves = self._meeting_analysis.analysis.get("facilitation_moves", [])
        if not isinstance(moves, list):
            return "", None
        rank = {"high": 0, "medium": 1, "low": 2}
        ordered = sorted(
            [m for m in moves if isinstance(m, dict)],
            key=lambda m: rank.get(str(m.get("priority", "")).lower(), 9),
        )
        for move in ordered:
            phrase = str(move.get("phrase", "")).strip()
            priority = str(move.get("priority", "")).strip().lower()
            if not phrase or not move_voice_allowed(self._proactive_level, priority):
                continue
            key = self._move_key(move)
            if key in self._announced_move_keys:
                continue
            return key, move
        return "", None

    def _prune_announced_moves(self, moves: list[dict]) -> None:
        """解析更新で消えた進行提案は、将来の再提案を許可する。"""
        current = {
            self._move_key(m)
            for m in moves
            if isinstance(m, dict) and str(m.get("phrase", "")).strip()
        }
        self._announced_move_keys.intersection_update(current)

    def _maybe_announce_facilitation_move(
        self,
        now: float,
        *,
        require_idle_timeout: bool = True,
    ) -> bool:
        """条件を満たす進行提案を1件だけ発話する。

        require_idle_timeout=False の場合は解析直後の即時提案で、長い沈黙は待たず
        VoiceGate の間合い・声の予算だけで判定する。
        """
        silence = now - max(self._last_transcript_at, self._speech_input.last_voice_at)
        cooldown = now - self._last_silence_trigger_at
        move_key, move = self._select_facilitation_move()
        if not SILENCE_TRIGGER_ENABLED:
            return False
        if self.is_speaking or self._announcing.is_set():
            return False
        if not move:
            return False
        if require_idle_timeout and silence <= SILENCE_TRIGGER_SECONDS:
            logger.info(
                "[Move] 保留: 長い沈黙待ち silence=%.0fs threshold=%.0fs",
                silence,
                SILENCE_TRIGGER_SECONDS,
            )
            return False
        if require_idle_timeout and cooldown <= SILENCE_TRIGGER_SECONDS * 2:
            return False

        self._voice_gate.register(move_key, now)
        if not self._voice_gate.can_speak(
            move_key,
            now,
            is_speaking=False,
            silence_dur=silence,
            urgency="normal",
        ):
            logger.info(
                "[Move] 保留: 間合い/クールダウン待ち silence=%.0fs priority=%s phrase=%s",
                silence,
                move.get("priority", ""),
                str(move.get("phrase", ""))[:60],
            )
            return False

        phrase = move["phrase"]
        kind = f"move:{move['type']}"
        logger.info("[Silence] %.0f秒沈黙 → 進行提案: %s", silence, phrase)
        self._last_silence_trigger_at = now
        self._voice_gate.note_spoken(now)
        self._announced_move_keys.add(move_key)
        self._announce(phrase, kind)
        return True

    def start_question_recording(self) -> None:
        if not self._is_running:
            self.events.on_conversation({"state": "error", "message": "音声入力を準備中です。少し待ってお試しください。"})
            return
        if self._speech_input.question_busy:
            self.events.on_conversation({"state": "error", "message": "前の音声を処理中です。少し待ってお試しください。"})
            return
        if self._speaking.is_set():
            self.stop_ai()
        with self._conversation_lock:
            if self._speaking.is_set() and self._response_conversation_turn is not None:
                self.events.on_conversation({
                    "turn": self._response_conversation_turn, "state": "interrupted", "text": self._conversation_answer,
                })
            self._conversation_turn += 1
            self._conversation_answer = ""
        self._speech_input.start_question_recording(background=True)

    def end_question_recording(self) -> None:
        self._speech_input.end_question_recording()

    def _on_question(self, question: str, context_override: str | None = None) -> None:
        """ユーザーの自由質問をAIに投げる（SYSTEM_PROMPT_CHAT 使用）。"""
        turn = self._conversation_turn
        self.events.on_conversation({"turn": turn, "state": "waiting", "question": question})
        # 録音はすぐ始めるが、次の生成とTTSリセットは旧ワーカーの終了後にする。
        # 遅いストリームの通知・音声が次の応答に混ざらないよう直列化する。
        if self._response_thread:
            self._response_thread.join(timeout=5)
            if self._response_thread.is_alive():
                logger.warning("[Conversation] 中断した応答の終了待ちがタイムアウトしました")
                self.events.on_conversation({
                    "turn": turn, "state": "error",
                    "message": "前の返答の終了に時間がかかっています。少し待って、もう一度話してください。",
                })
                return
        context = context_override if context_override is not None else self._read_context()
        prompt_body = build_question_prompt(
            question=question,
            context=context,
            analysis=self._meeting_analysis.analysis,
            history=self._conversation_history,
        )
        self._conversation_history.append({"role": "user", "content": question})
        self._stop_requested.clear()
        if self._tts_enabled:
            self._tts_player.reset()
        self._speaking.set()
        self.events.on_state("thinking")
        self.events.on_conversation({"turn": turn, "state": "thinking"})
        self._response_conversation_turn = turn
        self._response_thread = threading.Thread(
            target=self._stream_response, args=(prompt_body, SYSTEM_PROMPT_CHAT, turn), daemon=True,
        )
        self._response_thread.start()

    def stop_ai(self) -> None:
        """再生中のTTSとLLMストリームを即時中断する。"""
        if not self._speaking.is_set():
            return
        logger.info("[Stop] AI応答を中断します")
        self._stop_requested.set()
        if self._tts_enabled:
            self._tts_player.interrupt()
        self.llm.cancel_stream()
        # ストップ = 「今は要らない」の合図として能動音声を控えめにする（適応的バックオフ）
        self._voice_gate.note_dismissed(time.time())

    # ---- タイムキーパー（能動的な音声司会） ----

    def _announce(self, text: str, kind: str) -> None:
        """能動音声の一言を短く読み上げ、イベントとログに記録する。

        AI応答用の _tts_player は使わず直接 synth/再生する（割り込みの一言なので独立させる）。
        _announcing 中は次tickの重複発話を防ぐガードになる。
        """
        if not text:
            return
        # 通知イベントとログは常時、音声はTTS有効時のみ。
        self.events.on_timekeeper_announce(text, kind)
        logger.info("[Timekeeper] %s: %s", kind, text)
        if not self._tts_enabled:
            return
        self._announcing.set()

        def _run() -> None:
            try:
                self.tts.speak(text)
            except Exception as e:
                logger.debug("[Timekeeper] 読み上げ失敗: %s", e)
            finally:
                self._announcing.clear()

        threading.Thread(target=_run, daemon=True).start()

    def _timekeeper_loop(self) -> None:
        """一定間隔でタイムキーパーの越え目を監視し、間合いと予算が許せば発話する。

        - poll() の候補を積極度で絞り、VoiceGate で「間合い＋声の予算」を満たす1件だけ発話。
        - 満たさなければ発話せず保留（次tickで再評価）。
        """
        while self._is_running:
            time.sleep(TIMEKEEPER_TICK_SEC)
            if not self._is_running:
                break
            if not self._timekeeper.active:
                continue

            now = time.time()
            is_busy = self.is_speaking or self._announcing.is_set()
            silence_dur = now - max(self._last_transcript_at, self._speech_input.last_voice_at)

            for m in self._timekeeper.poll(now):
                self._voice_gate.register(m.key, now)
                if not voice_allowed(self._proactive_level, m):
                    continue  # このレベルでは音声化しない（視覚表示は継続）
                if self._voice_gate.can_speak(
                    m.key,
                    now,
                    is_speaking=is_busy,
                    silence_dur=silence_dur,
                    urgency=m.urgency,
                ):
                    self._announce(build_phrase(m), m.kind)
                    self._timekeeper.acknowledge(m.key)
                    self._voice_gate.note_spoken(now)
                    break  # 1tickにつき最大1発話（予算で間隔も担保）

    def start(self):
        logger.info("=== facilitator-ai 起動中 ===")

        self._speech_input.start(self._session_id)
        self._is_running = True

        # 4. トリガーキー設定・開始
        self.trigger.set_callback(self._on_trigger)
        self.trigger.start()

        # 5. バックグラウンド解析ループ（下バー用）。必要なければ .env で無効化できる
        if ANALYSIS_ENABLED:
            self._analysis_thread = threading.Thread(
                target=self._analysis_loop, daemon=True
            )
            self._analysis_thread.start()
            logger.info(f"[Analysis] バックグラウンド解析を開始（{ANALYSIS_INTERVAL}秒間隔）")

        # 5.5. 立場の違うAIの吹き出し
        if PERSONA_ENABLED:
            self._persona_thread = threading.Thread(
                target=self._persona_loop, daemon=True
            )
            self._persona_thread.start()
            logger.info(f"[Personas] {len(PERSONAS)}人の意見生成を開始（{PERSONA_INTERVAL}秒間隔）")

        # 6. タイムキーパー（能動的な音声司会）。アジェンダに時間配分がある時だけ起動する
        if TIMEKEEPER_ENABLED and self._timekeeper.active:
            self._timekeeper.begin(time.time())
            self._timekeeper_thread = threading.Thread(
                target=self._timekeeper_loop, daemon=True
            )
            self._timekeeper_thread.start()
            total_min = int(round(self._timekeeper.meeting_total_sec / 60))
            logger.info(
                "[Timekeeper] 開始（全体%d分 / 積極度=%s / 監視%.0f秒間隔）",
                total_min, self._proactive_level, TIMEKEEPER_TICK_SEC,
            )

        logger.info("=== 起動完了 ===")
        logger.info(f"このターミナルで '{self.trigger.trigger_key}' キーを押すとAIがファシリテーション応答を生成します")
        logger.info("Ctrl+C で終了")

    def _make_summary_title(self) -> str:
        """保存ファイル名用の短いタイトルを生成する。"""
        return SummaryWriter.make_title(
            self._meeting_analysis.analysis,
            self._agenda.items,
        )

    def _save_summary(self) -> None:
        """会議終了時にアジェンダ論点と分析結果をMarkdownで保存する。"""
        try:
            writer = getattr(self, "_summary_writer", None) or SummaryWriter(SUMMARY_DIR)
            out_path = writer.save(
                session_id=self._session_id,
                analysis=self._meeting_analysis.analysis,
                agenda_items=self._agenda.items,
                agenda_notes=self._meeting_analysis.agenda_notes,
                topics=self._meeting_analysis.topics,
            )
            logger.info("[Summary] 保存しました: %s", out_path)
        except Exception as e:
            logger.error("[Summary] 保存に失敗しました: %s", e)

    def stop(self):
        logger.info("シャットダウン中...")
        self._is_running = False
        self._speech_input.close()
        if AUTO_SUMMARY_ENABLED:
            self._save_summary()
        self.trigger.stop()
        self._tts_player.stop()
        logger.info("終了しました")


def main(agenda_file: str = ""):
    app = FacilitatorAI(agenda_file=agenda_file)

    def _sigint_handler(sig, frame):
        print("\n終了します...")
        app.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, _sigint_handler)

    app.start()

    # メインスレッドを維持（キー監視は別スレッドで動作）
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        app.stop()


if __name__ == "__main__":
    main()
