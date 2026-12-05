"use client";
import { useState } from "react";
import Link from "next/link";
import { Check, Filter, Search, X } from "lucide-react";

type Props = {
  q: string;
  segment: string;
  responsible: string;
  segments: string[];
};

export function DirectoryFilters({ q, segment, responsible, segments }: Props) {
  const count = Number(Boolean(segment)) + Number(Boolean(responsible));
  const [open, setOpen] = useState(Boolean(count));
  return (
    <form className="directory-filters" action="/accounts" method="get">
      <div className="filter-toolbar">
        <label className="search-field">
          <Search size={16} />
          <input
            aria-label="Поиск клиентов"
            type="search"
            name="q"
            maxLength={160}
            placeholder="Название или код клиента"
            defaultValue={q}
          />
          <button
            type="submit"
            className="search-submit"
            aria-label="Найти клиентов"
            title="Найти клиентов"
          >
            ↵
          </button>
        </label>
        <button
          type="button"
          className={`filter-trigger ${open ? "selected" : ""}`}
          onClick={() => setOpen(!open)}
          aria-expanded={open}
          aria-controls="directory-options"
        >
          <Filter size={15} />
          Фильтры{count > 0 && <b>{count}</b>}
        </button>
      </div>
      <div id="directory-options" className="filter-options" hidden={!open}>
        <label>
          Сегмент
          <select name="segment" defaultValue={segment}>
            <option value="">Все сегменты</option>
            {segments.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </label>
        <label>
          Ответственный
          <select name="with_primary_contact" defaultValue={responsible}>
            <option value="">Все клиенты</option>
            <option value="true">Назначен</option>
            <option value="false">Не назначен</option>
          </select>
        </label>
        <button type="submit" className="button small">
          <Check size={14} />
          Применить
        </button>
      </div>
      {(count > 0 || q) && (
        <Link className="clear-link" href="/accounts">
          <X size={13} />
          Сбросить условия
        </Link>
      )}
    </form>
  );
}
