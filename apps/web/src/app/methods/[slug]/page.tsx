import type { Metadata } from "next";
import { notFound } from "next/navigation";

import Link from "@/components/Link";
import TextPage from "@/components/TextPage";
import { withBase } from "@/lib/base-path";
import { renderMarkdown } from "@/lib/markdown";
import { methodsPages } from "@/lib/methods";
import { pageMeta, pagePath, REPO } from "@/lib/site";

export const dynamicParams = false;

export const generateStaticParams = () => methodsPages().map(({ slug }) => ({ slug }));

type Props = { params: Promise<{ slug: string }> };

const find = async ({ params }: Props) => {
  const { slug } = await params;
  return methodsPages().find((m) => m.slug === slug);
};

export async function generateMetadata(props: Props): Promise<Metadata> {
  const m = await find(props);
  if (!m) return {};
  return pageMeta({
    title: `${m.title}: how it is made`,
    description: `${m.question} The data, the thresholds, the checks and the known errors.`,
    path: `/methods/${m.slug}`,
  });
}

/** The pages are read in two places. On GitHub `places.md` is the file next to
 *  this one; here it is a page of the site. */
function follow(href: string): string {
  const slug = /^([a-z0-9-]+)\.md$/.exec(href)?.[1];
  if (slug) return withBase(pagePath(`/methods/${slug}`));
  return /^(https?:|#)/.test(href) ? href : `${REPO}/blob/main/docs/methods/${href}`;
}

export default async function MethodsPage(props: Props) {
  const m = await find(props);
  if (!m) notFound();
  return (
    <TextPage section="/methods">
      <Link className="back" href="/methods">
        ← How everything is made
      </Link>
      {m.pending && (
        <p className="note">
          This layer is not built yet. What follows is the plan for it, and some of it is still to
          be written.
        </p>
      )}
      {m.onMap && m.onMap !== m.title && (
        <p className="about-file">On the map this layer is called “{m.onMap}”.</p>
      )}
      <div className="doc" dangerouslySetInnerHTML={{ __html: renderMarkdown(m.body, follow) }} />
      <p className="edit">
        <a href={`${REPO}/edit/main/docs/methods/${m.slug}.md`}>Suggest a change to this page</a>
      </p>
    </TextPage>
  );
}
