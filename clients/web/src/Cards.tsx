import { choiceText } from "@enzo/chat";
import type { Card } from "@enzo/sdk";
import { safeUrl } from "./Markdown.tsx";

/**
 * Cards a reply showed (spec §10.3, ADR 0042): options to pick from, a list, an agenda, products.
 * Every field is plain text (React escapes it); a source is a web address only, shown as its site.
 * Picking an option puts it in the composer, for the user to send or change.
 */
export function Cards({ cards, onChoose }: { cards: Card[]; onChoose: (text: string) => void }) {
  return (
    <div className="cards">
      {cards.map((card, n) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: a reply's cards never change order
        <section key={n} className={`card card-${card.kind}`} aria-label={card.title}>
          <h3>{card.title}</h3>
          <ol>
            {card.items.map((item, i) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: a card's items never change
              <li key={i}>
                {card.kind === "agenda" && <span className="card-when">{item.when}</span>}
                <div className="card-body">
                  <div className="card-head">
                    <strong>{item.title}</strong>
                    {item.price && <span className="card-price">{item.price}</span>}
                    {item.note && <span className="pill">{item.note}</span>}
                  </div>
                  {item.detail && <p>{item.detail}</p>}
                  {item.where && <small>{item.where}</small>}
                  {item.source && safeUrl(item.source) && (
                    <a
                      className="cite"
                      href={safeUrl(item.source)}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      {item.site ?? item.source}
                    </a>
                  )}
                </div>
                {card.kind === "options" && (
                  <button
                    type="button"
                    className="choose"
                    onClick={() => onChoose(choiceText(card, i))}
                  >
                    Choose
                  </button>
                )}
              </li>
            ))}
          </ol>
        </section>
      ))}
    </div>
  );
}
