const NETLIFY_URL = "https://www.netlify.com";
const CODE_OF_CONDUCT_URL =
  "https://github.com/CodewithJha/mutiny/blob/main/CODE_OF_CONDUCT.md";

/**
 * Hosting credit shown on the landing footer and in the workspace sidebar,
 * so it appears on the main page and every internal page.
 */
export function NetlifyCredit({
  className,
  showCodeOfConduct = false,
}: {
  className?: string;
  showCodeOfConduct?: boolean;
}) {
  return (
    <p className={className ? `netlify-credit ${className}` : "netlify-credit"}>
      <a href={NETLIFY_URL} target="_blank" rel="noopener noreferrer">
        This site is powered by Netlify
      </a>
      {showCodeOfConduct && (
        <a
          href={CODE_OF_CONDUCT_URL}
          target="_blank"
          rel="noopener noreferrer"
          className="netlify-credit-coc"
        >
          Code of Conduct
        </a>
      )}
    </p>
  );
}
