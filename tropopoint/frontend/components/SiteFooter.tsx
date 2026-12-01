import Link from "next/link";

/** Data-source line plus the site links every page carries (digital.gov contact-link
 *  standard: the link text is exactly "Contact"). On map views it is the last child of
 *  the bottom-right overlay rail; on document pages it closes the article. */
export default function SiteFooter({ source }: { source?: string }) {
  return (
    <footer className="site-footer">
      {source && <p className="data-note">{source}</p>}
      <nav aria-label="Site">
        <a href="mailto:you@example.com">Contact</a>
        <Link href="/data-notes">Technical notes</Link>
        <Link href="/privacy">Privacy</Link>
        <Link href="/terms">Terms</Link>
      </nav>
    </footer>
  );
}
