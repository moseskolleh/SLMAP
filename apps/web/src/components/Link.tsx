import NextLink from "next/link";
import type { ComponentProps } from "react";

/**
 * A link that costs nothing until it is followed.
 *
 * Next fetches the page behind every link that comes into view: opening the
 * list of districts would fetch all sixteen of them. Most readers of this site
 * pay for their data, and the page they do open is a few kilobytes away.
 */
export default function Link(props: ComponentProps<typeof NextLink>) {
  return <NextLink prefetch={false} {...props} />;
}
