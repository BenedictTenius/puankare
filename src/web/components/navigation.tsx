"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Building2,
  Calculator,
  Send,
  Mail,
  BookOpenText,
  ChevronRight,
  FlaskConical,
  Layers3,
  ListTree,
  Cable,
  PanelLeftClose,
  PanelLeftOpen,
  UsersRound,
} from "lucide-react";
import { useState } from "react";
import type { Workspace } from "@/lib/api";
import { initials } from "@/lib/view";

export function Frame({
  company,
  children,
}: {
  company: Workspace | null;
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const [collapsed, setCollapsed] = useState(false);
  const finance = pathname.startsWith("/finance");
  const campaigns = pathname.startsWith("/campaigns");
  const offers = pathname.startsWith("/offers");
  const knowledge = pathname.startsWith("/knowledge");
  const journal = pathname.startsWith("/events");
  const integrations = pathname.startsWith("/integrations");
  const isDetail = pathname.startsWith("/accounts/");
  const items = [
    {
      href: "/accounts",
      label: "Клиенты",
      icon: UsersRound,
      active: pathname.startsWith("/accounts"),
    },
    {
      href: "/events",
      label: "Журнал событий",
      icon: ListTree,
      active: journal,
    },
    {
      href: "/knowledge",
      label: "База знаний",
      icon: BookOpenText,
      active: knowledge,
    },
    { href: "/campaigns", label: "Кампании", icon: Send, active: campaigns },
    { href: "/offers", label: "Предложения", icon: Mail, active: offers },
    {
      href: "/finance",
      label: "Финансовая модель",
      icon: Calculator,
      active: finance,
    },
    {
      href: "/integrations",
      label: "Интеграции",
      icon: Cable,
      active: integrations,
    },
  ];
  return (
    <div className={`shell${collapsed ? " compact" : ""}`}>
      <a className="skip" href="#content">
        Перейти к содержимому
      </a>
      <aside className="sidebar">
        <Link href="/accounts" className="brand" aria-label="Регистр, клиенты">
          <span className="brand-mark" aria-hidden="true">
            <i />
            <i />
            <i />
          </span>
          <span className="nav-text">Регистр</span>
        </Link>
        <div className="tenant-block" title={company?.tenant_name}>
          <span className="tenant-icon">
            <Building2 size={19} />
          </span>
          <span className="nav-text">
            <small>Компания</small>
            <strong>{company?.tenant_name ?? "Кабинет"}</strong>
          </span>
        </div>
        <nav aria-label="Основная навигация">
          {items.map(({ href, label, icon: Icon, active }) => (
            <Link
              key={href}
              href={href}
              title={label}
              aria-label={label}
              aria-current={active ? "page" : undefined}
              className={`nav-link ${active ? "active" : ""}`}
            >
              <Icon size={19} />
              <span className="nav-text">{label}</span>
            </Link>
          ))}
        </nav>
        <div className="operator">
          <span className="operator-avatar">
            {company ? initials(company.operator_name) : "—"}
          </span>
          <span className="nav-text">
            <strong>{company?.operator_name ?? "Сотрудник"}</strong>
            <small>Сотрудник компании</small>
          </span>
        </div>
      </aside>
      <div className="main-column">
        <header className="topbar">
          <button
            className="collapse-button"
            aria-label={collapsed ? "Развернуть меню" : "Свернуть меню"}
            title={collapsed ? "Развернуть меню" : "Свернуть меню"}
            onClick={() => setCollapsed(!collapsed)}
          >
            {collapsed ? (
              <PanelLeftOpen size={18} />
            ) : (
              <PanelLeftClose size={18} />
            )}
          </button>
          <div className="breadcrumb">
            <Layers3 size={15} />
            <span>Кабинет</span>
            <ChevronRight size={13} />
            {isDetail ? (
              <>
                <Link href="/accounts">Клиенты</Link>
                <ChevronRight size={13} />
                <b>Карточка клиента</b>
              </>
            ) : (
              <b>
                {campaigns
                  ? "Кампании"
                  : offers
                    ? "Предложения"
                    : finance
                      ? "Финансовая модель"
                      : knowledge
                        ? "База знаний"
                        : integrations
                          ? "Интеграции"
                          : journal
                            ? "Журнал событий"
                            : "Клиенты"}
              </b>
            )}
          </div>
          <span className="demo-label">
            <FlaskConical size={14} /> Демоданные
          </span>
        </header>
        <main id="content" className="content">
          {children}
        </main>
      </div>
    </div>
  );
}
