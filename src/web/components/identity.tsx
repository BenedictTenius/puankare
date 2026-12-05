import { initials } from "@/lib/view";

export function AccountAvatar({
  name,
  large = false,
}: {
  name: string;
  large?: boolean;
}) {
  let hash = 0;
  for (const letter of name) hash = (hash * 31 + letter.charCodeAt(0)) >>> 0;
  return (
    <span
      aria-hidden="true"
      className={`avatar tint-${hash % 6}${large ? " large" : ""}`}
    >
      {initials(name)}
    </span>
  );
}
