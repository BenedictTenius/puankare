"use client";
import { CircleAlert, RotateCw } from "lucide-react";

export default function ErrorPage() {
  return (
    <section className="state-box" role="alert">
      <CircleAlert />
      <h1>Не удалось загрузить данные</h1>
      <p>Проверьте доступность API и повторите запрос.</p>
      <button className="button" onClick={() => window.location.reload()}>
        <RotateCw size={15} />
        Повторить
      </button>
    </section>
  );
}
