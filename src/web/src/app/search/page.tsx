import Chat from "@/components/Chat";
import PageHeader from "@/components/PageHeader";
import { Container } from "@/components/Section";

/** The chat column is exactly as tall as the viewport: the thread scrolls
 *  inside it and the composer stays put, rather than the page scrolling and
 *  taking the composer with it. */
export default function SearchPage() {
  return (
    <Container className="flex h-[100dvh] flex-col">
      <div id="content">
        <PageHeader eyebrow="chat · all roles" title="Search" />
      </div>
      <div className="min-h-0 flex-1">
        <Chat />
      </div>
    </Container>
  );
}
