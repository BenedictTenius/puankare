import Link from "next/link";
import { SearchX } from "lucide-react";

export default function NotFound() {
  return (
    <section className="state-box">
      <SearchX />
      <h1>Страница не найдена</h1>
      <p>Проверьте ссылку или выберите клиента в справочнике.</p>
      <Link className="button" href="/accounts">
        К клиентам
      </Link>
    </section>
  );
}
