"use client";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useFormStatus } from "react-dom";
import { Upload, RotateCw } from "lucide-react";
import { submitBatch } from "@/app/integrations/actions";
import type { Source } from "@/lib/integrations";

export function Submit({ children }: { children: React.ReactNode }) {
  const { pending } = useFormStatus();
  return (
    <button className="button" disabled={pending}>
      {pending ? "Сохранение…" : children}
    </button>
  );
}
export function Refresh({ queued }: { queued: number }) {
  const router = useRouter();
  useEffect(() => {
    if (!queued) return;
    const id = setInterval(() => router.refresh(), 1500);
    return () => clearInterval(id);
  }, [queued, router]);
  return (
    <button className="button outline small" onClick={() => router.refresh()}>
      <RotateCw size={14} />
      Обновить
    </button>
  );
}
export function ImportForm({ src, batchId }: { src: Source; batchId: string }) {
  const [mode, setMode] = useState(src.history_complete_at ? "update" : "page");
  const [content, setContent] = useState("");
  const [replaces, setReplaces] = useState("");
  function example() {
    const type =
      src.kind === "usage"
        ? "usage.recorded"
        : src.kind === "crm"
          ? "crm.account"
          : "billing.payment";
    const payload =
      type === "usage.recorded"
        ? { feature: "reports", result: "completed" }
        : type === "crm.account"
          ? { name: "Пример клиента" }
          : {
              payment_ref: "example-payment",
              order_ref: "example-order",
              status: "succeeded",
              amount_minor: 15000,
              currency: "RUB",
            };
    setContent(
      JSON.stringify(
        [
          {
            external_id: "example-event-1",
            schema_version: 1,
            occurred_at: "2026-01-08T11:00:00Z",
            account_ref: "example-account",
            event_type: type,
            payload,
          },
        ],
        null,
        2,
      ),
    );
  }
  return (
    <form className="sync-form" action={submitBatch}>
      <input type="hidden" name="source" value={src.source} />
      <input type="hidden" name="generation" value={src.generation} />
      <input type="hidden" name="cursor" value={src.cursor ?? ""} />
      <div className="form-pair">
        <label>
          Режим
          <select
            name="mode"
            value={mode}
            onChange={(e) => setMode(e.target.value)}
          >
            <option value="page">Страница истории</option>
            <option value="final">Последняя страница истории</option>
            <option value="update">Текущие обновления</option>
          </select>
        </label>
        <label>
          ID пакета
          <input name="batch" defaultValue={batchId} required maxLength={200} />
        </label>
      </div>
      {mode === "page" && (
        <label>
          Курсор следующей страницы
          <input name="next" required maxLength={1600} />
        </label>
      )}
      {mode === "final" &&
        (src.kind === "billing" || src.kind === "combined") && (
          <label className="check-label">
            <input type="checkbox" name="attest" />
            Подтверждаю полноту платёжной истории этого источника с начала
            продаж
          </label>
        )}
      <label>
        Массив событий в JSON
        <textarea
          name="events"
          required
          rows={7}
          value={content}
          onChange={(e) => setContent(e.target.value)}
          placeholder="[]"
        />
      </label>
      <div className="import-tools">
        <button type="button" className="text-link" onClick={example}>
          Вставить пример
        </button>
        <label className="text-link file-label">
          Загрузить JSON
          <input
            type="file"
            accept=".json,application/json"
            onChange={async (e) => {
              const file = e.target.files?.[0];
              if (file) setContent(await file.text());
            }}
          />
        </label>
      </div>
      <label>
        ID исправляемого пакета
        <input
          name="replaces"
          maxLength={200}
          placeholder="Для замены ошибочного пакета"
          value={replaces}
          onChange={(e) => setReplaces(e.target.value)}
        />
      </label>
      <Submit>
        <Upload size={15} />
        Принять пакет
      </Submit>
    </form>
  );
}
