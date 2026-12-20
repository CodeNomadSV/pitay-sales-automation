const intake = document.querySelector("#intake");
const message = document.querySelector("#message");
const token = document.querySelector("#token");
const submit = intake.querySelector("button");
const queue = document.querySelector("#queue");
const notice = document.querySelector("#notice");
const refreshButton = document.querySelector("#refresh");
let pending;

const statuses = {
  processing: "در حال پردازش", review: "در انتظار بررسی", approved: "تأیید شد",
  rejected: "رد شد", failed: "خطا در اجرای ایجنت",
};
const intents = {
  wholesale: "فروش عمده", product: "سؤال محصول", order_status: "پیگیری سفارش", other: "سایر",
};
const errors = { routing_unavailable: "ایجنت پذیرش پاسخ معتبر نداد.",
  drafting_unavailable: "ایجنت پاسخ‌نویس پاسخ معتبر نداد." };

async function request(path, data) {
  const headers = token.value ? { Authorization: "Bearer " + token.value } : {};
  if (data) headers["Content-Type"] = "application/json";
  const result = await fetch("/api/v1/" + path, data
    ? { method: "POST", headers, body: JSON.stringify(data) }
    : { headers });
  const body = await result.json();
  if (result.status === 401) throw new Error("توکن اپراتور را وارد کنید.");
  if (!result.ok && !(result.status === 502 && body.status === "failed")) {
    throw new Error("درخواست انجام نشد. دوباره تلاش کنید.");
  }
  return body;
}

function element(tag, value) {
  const node = document.createElement(tag);
  node.textContent = value;
  return node;
}

function action(card, label, callback) {
  const button = element("button", label);
  button.className = "secondary";
  button.addEventListener("click", async () => {
    const buttons = Array.from(card.querySelectorAll("button"));
    buttons.forEach((item) => { item.disabled = true; });
    try {
      await callback();
      await refresh();
    } catch (error) {
      notice.textContent = error.message;
    } finally {
      buttons.forEach((item) => { item.disabled = false; });
    }
  });
  card.append(button);
}

async function refresh() {
  const records = await request("cases");
  queue.replaceChildren();
  if (!records.length) queue.append(element("p", "هنوز درخواستی ثبت نشده است."));
  for (const record of records) {
    const card = element("article", "");
    const category = record.intent ? intents[record.intent] + " · " : "";
    card.append(element("h3", category + statuses[record.status]), element("p", record.message));
    const details = [];
    if (record.details.quantity) details.push(record.details.quantity + " بسته");
    if (record.details.package_weight_grams) details.push(record.details.package_weight_grams + " گرم برای هر بسته");
    if (details.length) card.append(element("p", details.join(" · ")));
    if (record.draft) {
      const draft = element("blockquote", record.draft);
      card.append(draft);
    }
    if (record.status === "review") {
      const review = decision => request("cases/" + record.event_id + "/review", { decision });
      action(card, "تأیید", () => review("approve"));
      action(card, "رد", () => review("reject"));
    }
    if (record.status === "approved" && record.intent === "wholesale") {
      card.append(element("p", "سرنخ در CRM آزمایشی ثبت شد."));
    }
    if (record.status === "failed") {
      card.append(element("p", errors[record.error]));
      action(card, "تلاش دوباره", () => request("events", {
        event_id: record.event_id, message: record.message, source: record.source,
      }));
    }
    queue.append(card);
  }
}

intake.addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = message.value.trim();
  if (text.length < 3) {
    notice.textContent = "لطفاً حداقل سه نویسه وارد کنید.";
    return;
  }
  if (pending?.message !== text) pending = { event_id: crypto.randomUUID(), message: text, source: "web" };
  submit.disabled = true;
  notice.textContent = "در حال پردازش پیام…";
  try {
    const record = await request("events", pending);
    pending = undefined;
    notice.textContent = record.status === "failed" ? errors[record.error] : statuses[record.status];
    await refresh();
  } catch (error) {
    notice.textContent = error.message;
  } finally {
    submit.disabled = false;
  }
});

refreshButton.addEventListener("click", () => refresh().catch(error => { notice.textContent = error.message; }));
refresh().catch(error => { notice.textContent = error.message; });
