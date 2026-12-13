(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  let bridge = null;
  let draggingWindow = false;
  const comments = createSpeechBubbles({ root: $("bubble-stage"), onMask: mask });
  const bubbleStage = $("bubble-stage");
  let bubbleDrag = null;

  function clampBubbles() {
    if (!bubbleStage.style.top) return;
    bubbleStage.style.left = `${Math.max(0, Math.min(parseFloat(bubbleStage.style.left), innerWidth - bubbleStage.offsetWidth))}px`;
    bubbleStage.style.top = `${Math.max(0, Math.min(parseFloat(bubbleStage.style.top), innerHeight - bubbleStage.offsetHeight))}px`;
    mask();
  }
  bubbleStage.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || event.target.closest("button")) return;
    const banner = event.target.closest(".lower-third");
    if (!banner) return;
    const rect = bubbleStage.getBoundingClientRect();
    bubbleDrag = { pointerId: event.pointerId, x: event.clientX - rect.left, y: event.clientY - rect.top };
    bubbleStage.style.left = `${rect.left}px`;
    bubbleStage.style.top = `${rect.top}px`;
    bubbleStage.style.bottom = "auto";
    bubbleStage.style.transform = "none";
    draggingWindow = true;
    bubbleStage.setPointerCapture(event.pointerId);
    mask();
    event.preventDefault();
  });
  bubbleStage.addEventListener("pointermove", (event) => {
    if (!bubbleDrag || event.pointerId !== bubbleDrag.pointerId) return;
    bubbleStage.style.left = `${Math.max(0, Math.min(event.clientX - bubbleDrag.x, innerWidth - bubbleStage.offsetWidth))}px`;
    bubbleStage.style.top = `${Math.max(0, Math.min(event.clientY - bubbleDrag.y, innerHeight - bubbleStage.offsetHeight))}px`;
  });
  function stopBubbleDrag() {
    if (!bubbleDrag) return;
    bubbleDrag = null;
    draggingWindow = false;
    mask();
  }
  bubbleStage.addEventListener("pointerup", stopBubbleDrag);
  bubbleStage.addEventListener("pointercancel", stopBubbleDrag);
  bubbleStage.addEventListener("lostpointercapture", stopBubbleDrag);

  function setMuted(value) {
    $("pause").textContent = value ? "再開" : "一時停止";
    $("pause").setAttribute("aria-pressed", String(value));
  }

  function mask() {
    if (!bridge) return;
    if (draggingWindow) {
      bridge.reportMaskRects(JSON.stringify([{ x: 0, y: 0, w: innerWidth, h: innerHeight }]));
      return;
    }
    const rects = [...document.querySelectorAll(".hit")]
      .filter((node) => node.getClientRects().length)
      .map((node) => {
        const r = node.getBoundingClientRect();
        return { x: Math.floor(r.x) - 5, y: Math.floor(r.y) - 5,
          w: Math.ceil(r.width) + 10, h: Math.ceil(r.height) + 10 };
      });
    bridge.reportMaskRects(JSON.stringify(rects));
  }

  function showMinutes(value) {
    $("minutes").hidden = !value;
    $("toggle").setAttribute("aria-expanded", String(value));
    (value ? $("close") : $("toggle")).focus();
    mask();
  }

  const minutes = $("minutes");
  const heading = minutes.querySelector(".heading");
  const resizeHandle = $("minutes-resize");
  let drag = null;
  let resize = null;
  function clampMinutes() {
    if (!minutes.style.top) return;
    const left = Math.max(0, Math.min(parseFloat(minutes.style.left), innerWidth - minutes.offsetWidth));
    const top = Math.max(0, Math.min(parseFloat(minutes.style.top), innerHeight - minutes.offsetHeight));
    minutes.style.left = `${left}px`;
    minutes.style.top = `${top}px`;
    mask();
  }
  heading.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || event.target.closest("button")) return;
    const rect = minutes.getBoundingClientRect();
    drag = { x: event.clientX - rect.left, y: event.clientY - rect.top };
    minutes.style.left = `${rect.left}px`;
    minutes.style.top = `${rect.top}px`;
    minutes.style.bottom = "auto";
    draggingWindow = true;
    heading.setPointerCapture(event.pointerId);
    mask();
    event.preventDefault();
  });
  heading.addEventListener("pointermove", (event) => {
    if (!drag) return;
    minutes.style.left = `${Math.max(0, Math.min(event.clientX - drag.x, innerWidth - minutes.offsetWidth))}px`;
    minutes.style.top = `${Math.max(0, Math.min(event.clientY - drag.y, innerHeight - minutes.offsetHeight))}px`;
  });
  function stopMinutesDrag() {
    if (!drag) return;
    drag = null;
    draggingWindow = false;
    mask();
  }
  heading.addEventListener("pointerup", stopMinutesDrag);
  heading.addEventListener("pointercancel", stopMinutesDrag);

  resizeHandle.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    const rect = minutes.getBoundingClientRect();
    minutes.style.left = `${rect.left}px`;
    minutes.style.top = `${rect.top}px`;
    minutes.style.bottom = "auto";
    resize = { x: event.clientX, y: event.clientY, width: rect.width, height: rect.height };
    draggingWindow = true;
    resizeHandle.setPointerCapture(event.pointerId);
    mask();
    event.preventDefault();
  });
  resizeHandle.addEventListener("pointermove", (event) => {
    if (!resize) return;
    const maxWidth = innerWidth - minutes.offsetLeft;
    const maxHeight = innerHeight - minutes.offsetTop;
    minutes.style.width = `${Math.max(280, Math.min(maxWidth, resize.width + event.clientX - resize.x))}px`;
    minutes.style.height = `${Math.max(170, Math.min(maxHeight, resize.height + event.clientY - resize.y))}px`;
  });
  function stopMinutesResize() {
    if (!resize) return;
    resize = null;
    draggingWindow = false;
    mask();
  }
  resizeHandle.addEventListener("pointerup", stopMinutesResize);
  resizeHandle.addEventListener("pointercancel", stopMinutesResize);
  new ResizeObserver(mask).observe(minutes);

  const summary = $("summary");

  function transcript(text, ts) {
    if (!text) return;
    const scroll = $("scroll");
    const atBottom = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 50;
    const row = document.createElement("li");
    const time = document.createElement("time");
    const content = document.createElement("span");
    time.textContent = ts || "";
    content.textContent = text;
    row.append(time, content);
    $("lines").append(row);
    while ($("lines").children.length > 200) $("lines").firstChild.remove();
    if (atBottom) scroll.scrollTop = scroll.scrollHeight;
  }

  function selectMinutesTab(summaryTab) {
    $("scroll").hidden = summaryTab;
    $("agenda-summary").hidden = !summaryTab;
    $("transcript-tab").setAttribute("aria-selected", String(!summaryTab));
    $("agenda-summary-tab").setAttribute("aria-selected", String(summaryTab));
    (summaryTab ? $("agenda-summary-tab") : $("transcript-tab")).focus();
    mask();
  }
  $("transcript-tab").onclick = () => selectMinutesTab(false);
  $("agenda-summary-tab").onclick = () => selectMinutesTab(true);
  $("minutes-tabs").addEventListener("keydown", (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    selectMinutesTab(event.target.id === "transcript-tab");
  });
  const agendaNotes = new Map();
  let agendaItems = [];
  function renderAgendaNotes() {
    const container = $("agenda-summary-notes");
    container.replaceChildren();
    $("agenda-summary-text").hidden = agendaItems.length > 0;
    for (const item of [...agendaItems, ...[...agendaNotes.keys()].filter((name) => !agendaItems.includes(name))]) {
      const notes = agendaNotes.get(item)?.length ? agendaNotes.get(item) : ["まだ論点はありません。"];
      const heading = document.createElement("h2");
      heading.textContent = item;
      const list = document.createElement("ul");
      for (const note of notes) {
        const line = document.createElement("li");
        line.textContent = note;
        list.append(line);
      }
      container.append(heading, list);
    }
  }

  let summaryPending = false;
  let lastSummary = null;
  let translating = false;
  let summaryTimer = 0;
  let summaryStartedAt = 0;
  const SUMMARY_LINES = ["議論全体を読み込んでいます", "出てきた意見を整理しています", "論点を3つに絞り込んでいます", "提案の形に組み立てています", "言葉を仕上げています"];
  const characterDir = new URL(window.lowerThirdCharacterDir ?? "../../../assets/character/", document.baseURI);
  // 画像は配布物に含まれない。無ければキャラなしで表示する。
  function setAvatar(img, name) {
    img.onerror = () => { img.hidden = true; };
    img.hidden = false;
    img.src = new URL(name + ".png", characterDir).href;
  }
  function showSummary(value) {
    if (value && !conversation.hidden) showConversation(false);
    summary.hidden = !value;
    if (!value) clearInterval(summaryTimer);
    else if (summaryPending) summaryTick();
    $("summarize").setAttribute("aria-expanded", String(value));
    (value ? $("summary-close") : $("summarize")).focus();
    mask();
  }

  function summaryTick() {
    if (summary.hidden) return;
    clearInterval(summaryTimer);
    const update = () => {
      const seconds = Math.floor((Date.now() - summaryStartedAt) / 1000);
      $("summary-say").textContent = SUMMARY_LINES[Math.min(Math.floor(seconds / 6), SUMMARY_LINES.length - 1)];
      $("summary-elapsed").textContent = `${seconds}秒`;
    };
    update();
    summaryTimer = setInterval(update, 1000);
  }

  function summaryKeywords(words) {
    // 2周分並べて -50% 動かすと継ぎ目なくループする。
    const fill = (lane, list) => {
      lane.replaceChildren();
      for (const word of [...list, ...list]) {
        const span = document.createElement("span");
        span.textContent = word;
        lane.append(span);
      }
    };
    fill($("summary-lane-a"), words.filter((_, i) => i % 2 === 0));
    fill($("summary-lane-b"), words.filter((_, i) => i % 2 === 1));
  }

  function summaryResult(data) {
    const loading = data.state === "loading";
    if (loading && summaryPending) {
      if (Array.isArray(data.keywords)) summaryKeywords(data.keywords);
      return;
    }
    summaryPending = loading;
    lastSummary = data.state === "done" ? data : null;
    translating = false;
    const isEn = data.lang === "en" && !!data.en;
    // 英訳済みなら言語切替ボタンとして働く（英訳⇄日本語）
    $("summary-translate").disabled = !lastSummary;
    $("summary-translate").textContent = isEn ? "日本語" : data.en ? "English" : "英訳";
    $("summary-context").textContent = isEn ? "From the whole meeting" : "会議全体から";
    $("summary-retry").textContent = isEn ? "Summarize again" : "もう一度まとめる";
    $("summary-close").setAttribute("aria-label", isEn ? "Close summary" : "まとめを閉じる");
    $("summary-retry").disabled = loading;
    $("summarize").disabled = loading;
    summary.setAttribute("aria-busy", String(loading));
    summary.dataset.state = data.state;
    $("summary-loading").hidden = !loading;
    $("summary-status").textContent = data.state === "error" ? data.message : "";
    const en = isEn ? data.en : null;
    $("summary-title").textContent = data.state === "done" ? en?.heading || data.heading : loading ? "まとめを作成中" : "まとめ";
    $("summary-lead").textContent = data.state === "done" ? en?.lead || data.lead || "" : "";
    $("summary-cards").replaceChildren();
    $("summary-badge").hidden = true;
    clearInterval(summaryTimer);
    if (loading) {
      summaryStartedAt = Date.now();
      summaryKeywords(Array.isArray(data.keywords) ? data.keywords : []);
      setAvatar($("summary-character"), "normal");
      summaryTick();
    }
    if (data.state === "done" && Array.isArray(data.points)) {
      setAvatar($("summary-badge"), "reacting");
      const section = (label, text, className) => {
        const box = document.createElement("div");
        const name = document.createElement("span");
        const body = document.createElement("p");
        box.className = className;
        name.textContent = label;
        body.textContent = text;
        box.append(name, body);
        return box;
      };
      data.points.slice(0, 3).forEach((point, i) => {
        const card = document.createElement("article");
        card.className = "summary-card";
        card.style.setProperty("--i", i);
        const number = document.createElement("span");
        const title = document.createElement("h2");
        const detail = document.createElement("p");
        number.className = "summary-number";
        number.textContent = "0" + (i + 1);
        const pen = en?.points?.[i];
        title.textContent = pen?.title || point.title;
        detail.className = "summary-detail";
        detail.textContent = pen?.detail || point.detail;
        card.append(number, title, detail,
          section(en ? "From the discussion" : "議論より", pen?.evidence || point.evidence, "summary-evidence"),
          section(en ? "First step" : "最初の一歩", pen?.next_step || point.next_step, "summary-next"));
        $("summary-cards").append(card);
      });
    }
    mask();
  }

  function translateSummary() {
    if (!lastSummary || translating) return;
    if (lastSummary.en) {
      summaryResult({ ...lastSummary, lang: lastSummary.lang === "en" ? "ja" : "en" });
      return;
    }
    translating = true;
    $("summary-translate").disabled = true;
    $("summary-translate").textContent = "英訳中…";
    bridge?.translateSummary();
  }

  function summaryTranslated(en) {
    // 翻訳中にまとめが作り直されていたら捨てる
    if (!lastSummary || !translating) return;
    if (en.failed) {
      translating = false;
      $("summary-translate").disabled = false;
      $("summary-translate").textContent = "英訳（失敗・再試行）";
      return;
    }
    summaryResult({ ...lastSummary, en, lang: "en" });
  }

  function summarize() {
    showSummary(true);
    if (summaryPending) return;
    summaryResult({ state: "loading" });
    if (bridge) bridge.summarize();
    else {
      setTimeout(() => summaryResult({ state: "loading", keywords: ["AI", "チャット", "問い合わせ", "議事録", "ガイドライン", "研修", "社員", "活用", "セキュリティ", "共有"] }), 300);
      setTimeout(() => summaryResult({ state: "done", heading: "社内AI活用 3つの提案", lead: "まず安全に使える土台を整え、効果の見えやすい業務から広げていく。", points: [
        { title: "利用ガイドラインを先に整える", detail: "入力してよい情報の区分、使ってよいツール、出力の確認手順を1枚にまとめて全社に示す。迷いなく使える状態を作ることで、現場の利用の心理的ハードルと情報漏えいのリスクを同時に下げる。", evidence: "何を入れてよいかわからず使い控えている、という声が複数出ていた", next_step: "情報区分ごとの可否表を作り、法務・情シスに確認する" },
        { title: "問い合わせ対応から試す", detail: "社内の定型的な問い合わせにAIで回答案を作り、担当者が確認して返す運用を小さく始める。対応時間を記録して効果を数字で示し、次に広げる業務を選ぶ判断材料にする。", evidence: "問い合わせ対応の工数が重く、回答の質もばらつくという課題が挙がっていた", next_step: "対象にする問い合わせの種類を3つに絞って試行する" },
        { title: "使い方を共有する場を作る", detail: "部署ごとにうまくいったプロンプトや失敗例を持ち寄る場を月1回設け、社内チャットにも事例を蓄積する。詳しい人に知識が偏るのを防ぎ、活用の裾野を広げる。", evidence: "使いこなしている人とそうでない人の差が大きい、という指摘があった", next_step: "社内チャットに事例共有のチャンネルを作る" },
      ] }), 6000);
    }
  }

  const conversation = $("conversation");
  const conversationLog = $("conversation-log");
  const ptt = $("conversation-ptt");
  const conversationRows = new Map();
  let conversationTurn = 0;
  let conversationState = "idle";
  let conversationMessage = "";
  let conversationReady = true;
  let holding = false;
  let holdSource = null;
  let conversationDrag = null;
  let demoTurn = 0;
  let demoTimer = null;
  let demoAnswer = "";

  function conversationControls(message = conversationMessage) {
    ptt.setAttribute("aria-pressed", String(holding));
    ptt.disabled = !conversationReady || conversationState === "recognizing" || conversationState === "waiting";
    ptt.textContent = holding ? "離して送信" : ["thinking", "speaking"].includes(conversationState) ? "押して話す · 返答を中断" : "押して話す";
    $("conversation-status").textContent = message || (holding ? "聞いています…" : {
      recognizing: "音声を認識しています…", waiting: "前の返答を終了しています…",
      thinking: "考えています…", speaking: "返答中です。押して話すと中断できます。",
    }[conversationState] || (conversationReady ? "押している間に話してください" : "音声入力を準備しています…"));
  }

  function addConversationMessage(role, text) {
    $("conversation-empty").hidden = true;
    const row = document.createElement("article");
    row.className = "conversation-message";
    row.dataset.role = role;
    const label = document.createElement("strong");
    const body = document.createElement("p");
    const note = document.createElement("small");
    label.textContent = role === "user" ? "あなた" : "AI";
    body.textContent = text;
    row.append(label, body, note);
    conversationLog.append(row);
    return { body, note };
  }

  function conversationUpdate(data) {
    if (Number.isInteger(data.turn)) {
      if (data.turn < conversationTurn) return;
      conversationTurn = data.turn;
      const follow = conversationLog.scrollHeight - conversationLog.scrollTop - conversationLog.clientHeight < 60;
      if (data.question && !conversationRows.has(data.turn)) {
        addConversationMessage("user", data.question);
        conversationRows.set(data.turn, addConversationMessage("assistant", ""));
      }
      const row = conversationRows.get(data.turn);
      if (row) {
        if (typeof data.text === "string") row.body.textContent = data.text;
        row.note.textContent = data.state === "interrupted" ? "中断" : data.state === "error" ? "返答に失敗しました" : "";
        if (follow) conversationLog.scrollTop = conversationLog.scrollHeight;
      }
    }
    if (data.state === "error") { holding = false; holdSource = null; }
    if (!holding || data.state === "recording") {
      conversationState = data.state;
      conversationMessage = data.message || "";
      conversationControls();
    }
  }

  function beginConversation(source) {
    if (holding || ptt.disabled) return;
    holding = true;
    holdSource = source;
    conversationState = "recording";
    conversationMessage = "";
    conversationControls();
    if (bridge) bridge.startConversation();
    else {
      if (demoTimer !== null && demoTurn && conversationRows.has(demoTurn)) {
        const row = conversationRows.get(demoTurn);
        if (!row.note.textContent) conversationUpdate({ turn: demoTurn, state: "interrupted", text: demoAnswer });
      }
      clearInterval(demoTimer);
      demoTimer = null;
      demoTurn += 1;
      demoAnswer = "";
    }
  }

  function endConversation(source = holdSource) {
    if (!holding || source !== holdSource) return;
    holding = false;
    holdSource = null;
    conversationState = "recognizing";
    conversationMessage = "";
    conversationControls();
    if (bridge) bridge.endConversation();
    else {
      const turn = demoTurn;
      setTimeout(() => {
        conversationUpdate({ turn, state: "thinking", question: turn > 1 ? "それを詳しく教えて。" : "公開前に何を確認すればいい？" });
        const sentences = turn > 1
          ? ["残りのテストに重大な不具合がないかを確認します。", "その結果と担当者の判断をそろえて、公開を決めましょう。"]
          : ["残りの回帰テストを確認しましょう。", "水曜の結果を見て、金曜公開の可否を判断できます。"];
        demoTimer = setInterval(() => {
          if (sentences.length) {
            demoAnswer += sentences.shift();
            conversationUpdate({ turn, state: "speaking", text: demoAnswer });
          } else {
            clearInterval(demoTimer);
            demoTimer = null;
            conversationUpdate({ turn, state: "done", text: demoAnswer });
          }
        }, 650);
      }, 350);
    }
  }

  function showConversation(value) {
    if (!value) endConversation();
    if (value && !summary.hidden) showSummary(false);
    conversation.hidden = !value;
    if (value) clampConversation();
    $("toggle-conversation").setAttribute("aria-expanded", String(value));
    (value ? ptt : $("toggle-conversation")).focus();
    mask();
  }
  $("toggle-conversation").onclick = () => showConversation(conversation.hidden);
  $("conversation-close").onclick = () => showConversation(false);
  ptt.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    ptt.focus();
    beginConversation(event.pointerId);
    if (holding) ptt.setPointerCapture(event.pointerId);
    event.preventDefault();
  });
  for (const name of ["pointerup", "pointercancel", "lostpointercapture"]) {
    ptt.addEventListener(name, (event) => endConversation(event.pointerId));
  }
  ptt.addEventListener("keydown", (event) => {
    if (event.code !== "Space") return;
    event.preventDefault();
    if (!event.repeat) beginConversation("keyboard");
  });
  ptt.addEventListener("keyup", (event) => {
    if (event.code !== "Space") return;
    event.preventDefault();
    endConversation("keyboard");
  });
  ptt.addEventListener("blur", () => { if (holdSource === "keyboard") endConversation(); });
  window.addEventListener("blur", () => endConversation());
  document.addEventListener("visibilitychange", () => { if (document.hidden) endConversation(); });
  const conversationHeading = conversation.querySelector(".conversation-top");
  function clampConversation() {
    if (!conversation.style.top) return;
    conversation.style.left = `${Math.max(0, Math.min(parseFloat(conversation.style.left), innerWidth - conversation.offsetWidth))}px`;
    conversation.style.top = `${Math.max(0, Math.min(parseFloat(conversation.style.top), innerHeight - conversation.offsetHeight))}px`;
  }
  conversationHeading.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || event.target.closest("button")) return;
    const rect = conversation.getBoundingClientRect();
    conversationDrag = { x: event.clientX - rect.left, y: event.clientY - rect.top };
    conversation.style.left = `${rect.left}px`;
    conversation.style.top = `${rect.top}px`;
    conversation.style.right = "auto";
    conversation.style.bottom = "auto";
    draggingWindow = true;
    conversationHeading.setPointerCapture(event.pointerId);
    mask();
    event.preventDefault();
  });
  conversationHeading.addEventListener("pointermove", (event) => {
    if (!conversationDrag) return;
    conversation.style.left = `${event.clientX - conversationDrag.x}px`;
    conversation.style.top = `${event.clientY - conversationDrag.y}px`;
    clampConversation();
  });
  for (const name of ["pointerup", "pointercancel", "lostpointercapture"]) {
    conversationHeading.addEventListener(name, () => {
      if (!conversationDrag) return;
      conversationDrag = null;
      draggingWindow = false;
      mask();
    });
  }

  $("toggle").onclick = () => showMinutes($("minutes").hidden);
  $("close").onclick = () => showMinutes(false);
  $("screen").onclick = () => bridge?.cycleScreen();
  $("pause").onclick = () => {
    if (bridge) bridge.toggleMute(setMuted);
    else setMuted($("pause").getAttribute("aria-pressed") !== "true");
  };
  $("toggle-bubbles").onclick = () => {
    bubbleStage.hidden = !bubbleStage.hidden;
    $("toggle-bubbles").textContent = bubbleStage.hidden ? "コメントを表示" : "コメントを隠す";
    $("toggle-bubbles").setAttribute("aria-pressed", String(!bubbleStage.hidden));
    mask();
  };
  $("quit").onclick = () => bridge?.quit();
  $("summarize").onclick = summarize;
  $("summary-retry").onclick = summarize;
  $("summary-translate").onclick = translateSummary;
  $("summary-close").onclick = () => showSummary(false);
  document.addEventListener("keydown", (event) => {
    if (!conversation.hidden && event.key === "Escape") {
      event.preventDefault();
      showConversation(false);
    } else if (!$("summary").hidden) {
      if (event.key === "Escape") {
        event.preventDefault();
        showSummary(false);
      }
    } else if (event.key === "Escape" && !$("minutes").hidden) {
      showMinutes(false);
    }
  });
  window.addEventListener("resize", () => { clampMinutes(); clampBubbles(); clampConversation(); mask(); });
  document.fonts.ready.then(mask);

  function connect(value) {
    bridge = value;
    conversationReady = false;
    conversationControls();
    bridge.conversationUpdated.connect((json) => {
      try { conversationUpdate(JSON.parse(json)); }
      catch (error) { console.error(error); }
    });
    bridge.transcriptAppended.connect(transcript);
    bridge.manualSummaryUpdated.connect((json) => {
      try { summaryResult(JSON.parse(json)); }
      catch (error) {
        console.error(error);
        summaryResult({ state: "error", message: "まとめを表示できませんでした。もう一度お試しください。" });
      }
    });
    bridge.translationUpdated.connect((json) => {
      try { comments.translation(JSON.parse(json)); }
      catch (error) { console.error(error); }
    });
    bridge.summaryTranslated.connect((json) => {
      try { summaryTranslated(JSON.parse(json)); }
      catch (error) { console.error(error); }
    });
    bridge.personasUpdated.connect((json) => {
      try { comments.personas(JSON.parse(json)); }
      catch (error) { console.error(error); }
    });
    bridge.analysisUpdated.connect((json) => {
      try {
        const analysis = JSON.parse(json);
        $("agenda-summary-text").textContent = analysis.summary || "サマリーはまだありません。";
      }
      catch (error) { console.error(error); }
    });
    bridge.agendaLoaded.connect((json) => {
      try { agendaItems = JSON.parse(json).map((item) => item.text); renderAgendaNotes(); }
      catch (error) { console.error(error); }
    });
    bridge.agendaNotesUpdated.connect((json) => {
      try {
        const { item, notes } = JSON.parse(json);
        if (notes.length) {
          agendaNotes.set(item, notes);
          renderAgendaNotes();
        }
      } catch (error) { console.error(error); }
    });
    bridge.statusUpdated.connect((json) => {
      try {
        const status = JSON.parse(json);
        if (Number.isInteger(status.screen_total) && Number.isInteger(status.screen_index)) {
          $("screen").title = `次のディスプレイへ移動（現在 ${status.screen_index + 1}/${status.screen_total}）`;
          $("screen").disabled = status.screen_total < 2;
          requestAnimationFrame(mask);
        }
        if (typeof status.translate_enabled === "boolean") $("summary-translate").hidden = !status.translate_enabled;
        if (typeof status.muted === "boolean") setMuted(status.muted);
        if (typeof status.conversation_ready === "boolean") {
          conversationReady = status.conversation_ready;
          conversationControls();
        }
        $("conversation-demo").hidden = status.conversation_demo !== true;
        $("minutes-tabs").hidden = status.auto_summary_enabled !== true;
        if (status.auto_summary_enabled !== true && $("scroll").hidden) selectMinutesTab(false);
        comments.setDisplaySeconds(status.lower_third_display_seconds);
      } catch (error) { console.error(error); }
    });
    bridge.requestPersonas?.();
    bridge.requestAgenda?.();
    requestAnimationFrame(mask);
  }

  if (typeof QWebChannel !== "undefined" && typeof qt !== "undefined" && qt.webChannelTransport) {
    new QWebChannel(qt.webChannelTransport, (channel) => connect(channel.objects.bridge));
  } else {
    document.body.classList.add("demo");
    $("conversation-demo").hidden = false;
    $("screen").disabled = true;
    $("quit").disabled = true;
    comments.personas([
      { id: "affirmative", name: "推進派", text: "まずは社内から小さく試して、使い勝手を確かめましょう。" },
      { id: "skeptic", name: "慎重派", text: "公開前に、残りのテストが利用者に与える影響を確認したいです。" },
      { id: "neutral", name: "中立派", text: "公開日と公開条件を分けて考えると、判断しやすくなりそうです。" },
    ]);
    transcript("今日は、新機能のリリース条件を決めたいと思います。", "00:00");
  }
})();
