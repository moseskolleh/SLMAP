import fs from "node:fs/promises";
import path from "node:path";
import Link from "next/link";
import { notFound } from "next/navigation";
import type { Metadata } from "next";
import { renderMarkdown } from "@/lib/markdown";

const DOCS = path.join(process.cwd(), "..", "..", "docs", "methods");

export async function generateStaticParams() {
  const files = await fs.readdir(DOCS);
  return files
    .filter((f) => f.endsWith(".md") && f !== "README.md")
    .map((f) => ({ slug: f.replace(/\.md$/, "") }));
}

async function read(slug: string): Promise<string | null> {
  // Reject traversal — slug comes from the URL.
  if (!/^[a-z0-9-]+$/.test(slug)) return null;
  try {
    return await fs.readFile(path.join(DOCS, `${slug}.md`), "utf8");
  } catch {
    return null;
  }
}

export async function generateMetadata({
  params,
}: {
  params: Promise<{ slug: string }>;
}): Promise<Metadata> {
  const { slug } = await params;
  const md = await read(slug);
  const title = md?.match(/^#\s+(.*)$/m)?.[1] ?? slug;
  return { title: `${title} — methods` };
}

export default async function MethodsPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  const md = await read(slug);
  if (!md) notFound();

  return (
    <article className="prose">
      <Link className="back" href="/">
        ← Back to the map
      </Link>
      <div dangerouslySetInnerHTML={{ __html: renderMarkdown(md) }} />
    </article>
  );
}
