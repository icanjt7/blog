(() => {
  const storageKey = "briefwave.bid-plan.v1";
  const hour = 60 * 60 * 1000;
  const tasks = [
    ["eligibility", "자격·요구사항 확인 시작"],
    ["documents", "증빙 수집·서류 작성 시작"],
    ["review", "최종 검토 시작"],
    ["buffer", "제출 목표"],
  ];
  const formatter = new Intl.DateTimeFormat("ko-KR", {
    timeZone: "Asia/Seoul", month: "long", day: "numeric",
    weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  });

  function officialUrl(raw) {
    try {
      const url = new URL(raw);
      if (url.protocol === "https:" && ["www.g2b.go.kr", "g2b.go.kr"].includes(url.host)) {
        return url.href;
      }
    } catch {
      // A missing or malformed URL has no source link.
    }
    return "";
  }

  function deadlineTime(value) {
    if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value)) return NaN;
    return Date.parse(value + ":00+09:00");
  }

  function track(event) {
    window.gtag?.("event", event);
  }

  for (const card of document.querySelectorAll(".bid-card")) {
    const heading = card.querySelector("h3");
    const title = heading?.textContent.replace(/\s*↗\s*$/, "").trim();
    const deadline = card.querySelector("[data-deadline]")?.dataset.deadline ?? "";
    const source = officialUrl(heading?.querySelector("a")?.href);
    if (!title || /취소\s*공고/.test(title) || deadlineTime(deadline) <= Date.now()) continue;

    const link = document.createElement("a");
    link.className = "bid-plan-link";
    link.href = "./bid-plan.html#" + new URLSearchParams({ title, deadline, source });
    link.textContent = "이 공고 준비하기 →";
    link.addEventListener("click", () => track("bid_plan_open_from_notice"));
    card.append(link);
  }

  const form = document.querySelector("#bid-plan-form");
  if (!form) return;

  const result = document.querySelector("#bid-plan-result");
  const titleHeading = document.querySelector("#bid-plan-result-title");
  const summary = document.querySelector("#bid-plan-summary");
  const taskList = document.querySelector("#bid-plan-tasks");
  const status = document.querySelector("#bid-plan-status");
  const restore = document.querySelector("#bid-plan-restore");
  const sourceLine = document.querySelector("#bid-plan-source");
  let currentSource = "";
  let saved = null;

  try {
    saved = JSON.parse(localStorage.getItem(storageKey));
  } catch {
    // The planner remains available if storage is blocked.
  }

  function populate(plan) {
    form.reset();
    form.elements.title.value = (plan.title ?? "").slice(0, 300);
    form.elements.deadline.value = plan.deadline ?? "";
    currentSource = officialUrl(plan.source);
    sourceLine.hidden = !currentSource;
    sourceLine.querySelector("a").href = currentSource || "#";
    for (const [name] of tasks) {
      if (Number.isInteger(plan.hours?.[name])) {
        form.elements[name].value = plan.hours[name];
      }
    }
  }

  function render(plan) {
    const deadline = deadlineTime(plan.deadline);
    const now = Date.now();
    let time = deadline;
    const timeline = [...tasks].reverse().map(([name, label]) => {
      time -= plan.hours[name] * hour;
      return { label, time };
    }).reverse();

    titleHeading.textContent = plan.title;
    const message = deadline <= now ? "마감 시각이 지났습니다." :
      timeline[0].time < now ? "예상 시간대로라면 첫 작업을 이미 시작했어야 합니다." :
      "아래 시각을 기준으로 준비를 시작하세요.";
    summary.textContent = message + " · 공고 마감 " + formatter.format(deadline);
    taskList.replaceChildren();
    for (const item of timeline) {
      const row = document.createElement("li");
      const timeElement = document.createElement("time");
      timeElement.dateTime = new Date(item.time).toISOString();
      timeElement.toggleAttribute("data-past", item.time < now);
      timeElement.textContent = formatter.format(item.time) + " (한국시간)";
      row.append(item.label, timeElement);
      taskList.append(row);
    }
    result.hidden = false;
  }

  const params = new URLSearchParams(location.hash.slice(1));
  if (params.has("title")) {
    populate(Object.fromEntries(params));
    history.replaceState(null, "", location.pathname + location.search);
  } else if (saved) {
    populate(saved);
    if (form.checkValidity() && saved.hours) render(saved);
  }
  form.hidden = false;
  restore.hidden = !saved || !params.has("title");
  restore.addEventListener("click", () => {
    populate(saved);
    if (form.checkValidity() && saved.hours) render(saved);
    restore.hidden = true;
    status.textContent = "이전에 저장한 계획을 불러왔습니다.";
  });
  form.addEventListener("input", () => {
    result.hidden = true;
    status.textContent = "";
  });
  form.addEventListener("submit", event => {
    event.preventDefault();
    const values = new FormData(form);
    const plan = {
      title: values.get("title").trim(),
      deadline: values.get("deadline"),
      source: currentSource,
      hours: Object.fromEntries(tasks.map(([name]) => [name, Number(values.get(name))])),
    };
    if (!plan.title || !Number.isFinite(deadlineTime(plan.deadline))) {
      status.textContent = "공고명과 마감일시를 확인해주세요.";
      return;
    }
    render(plan);
    try {
      localStorage.setItem(storageKey, JSON.stringify(plan));
      saved = plan;
      restore.hidden = true;
      status.textContent = "이 브라우저에 계획을 저장했습니다.";
    } catch {
      status.textContent = "계획을 계산했습니다. 브라우저 설정으로 저장할 수 없습니다.";
    }
    track("bid_plan_created");
  });
})();
