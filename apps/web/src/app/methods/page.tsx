import Link from "@/components/Link";
import TextPage from "@/components/TextPage";
import { methodsPages } from "@/lib/methods";
import { pageMeta, REPO } from "@/lib/site";

export const metadata = pageMeta({
  title: "How everything is made",
  description:
    "For every layer on the map: the question it answers, the data behind it, every threshold, what it was checked against, and where it is wrong.",
  path: "/methods",
});

export default function Methods() {
  return (
    <TextPage section="/methods">
      <h1>How everything is made</h1>
      <p className="lede">
        Every layer has a page here before it is published. It says what question the layer
        answers, what data it is made from, every threshold that was chosen, what it was checked
        against, and where it is wrong.
      </p>
      <ul className="entries">
        {methodsPages().map((m) => (
          <li key={m.slug}>
            <h2>
              <Link href={`/methods/${m.slug}`}>{m.onMap ?? m.title}</Link>
              {m.pending && <em className="badge">Not built yet</em>}
            </h2>
            <p>{m.question}</p>
          </li>
        ))}
      </ul>
      <p>
        A page for a layer that is not built yet describes the plan, and says which parts are still
        to be written. The code that makes each layer is{" "}
        <a href={`${REPO}/tree/main/pipeline`}>in the repository</a>.
      </p>
    </TextPage>
  );
}
