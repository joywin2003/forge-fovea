import Reveal from "./Reveal";

export default function PageHeader({ eyebrow, title }: { eyebrow: string; title: string }) {
  return (
    <Reveal>
      <header className="pb-2 pt-10">
        <p className="meta">{eyebrow}</p>
        <h1 className="mt-2 font-display text-2xl font-medium tracking-tight sm:text-3xl">
          {title}
        </h1>
      </header>
    </Reveal>
  );
}
