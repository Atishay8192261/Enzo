import { choiceText } from "@enzo/chat";
import type { Card, CardItem } from "@enzo/sdk";
import { safeUrl } from "./Markdown.tsx";

/** An event's day as a tile: "DEC", "18", "Fri". Built from its parts, so no time zone moves it. */
export function dayTile(day: string | null | undefined): [string, string, string] | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day ?? "");
  if (!m) return null;
  const date = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  if (date.getMonth() !== Number(m[2]) - 1 || date.getDate() !== Number(m[3])) return null;
  return [
    date.toLocaleDateString("en-GB", { month: "short" }).toUpperCase(),
    String(date.getDate()),
    date.toLocaleDateString("en-GB", { weekday: "short" }),
  ];
}

function Source({ item }: { item: CardItem }) {
  const href = item.source ? safeUrl(item.source) : undefined;
  if (!href) return null;
  return (
    <a className="cite" href={href} target="_blank" rel="noopener noreferrer">
      {item.site ?? item.source}
    </a>
  );
}

function Head({ item }: { item: CardItem }) {
  return (
    <div className="card-head">
      <strong>{item.title}</strong>
      {item.price && <span className="card-price">{item.price}</span>}
      {item.note && <span className="pill">{item.note}</span>}
    </div>
  );
}

/** A calendar event: its day as a tile, then what, when and where. */
function EventItem({ item }: { item: CardItem }) {
  const tile = dayTile(item.date);
  return (
    <>
      {tile && (
        <span className="day-tile" aria-hidden="true">
          <span className="month">{tile[0]}</span>
          <span className="day">{tile[1]}</span>
          <span className="weekday">{tile[2]}</span>
        </span>
      )}
      <div className="card-body">
        <Head item={item} />
        <p className="card-time">{item.when}</p>
        {item.where && <small>{item.where}</small>}
        {item.detail && <p>{item.detail}</p>}
        <Source item={item} />
      </div>
    </>
  );
}

/** A flight or train: who runs it and its price, then leaves → gets in, with the time between. */
function TripItem({ item }: { item: CardItem }) {
  return (
    <div className="card-body">
      <Head item={item} />
      <div className="leg">
        <span className="end">
          <span className="time">{item.depart}</span>
          <small>{item.origin}</small>
        </span>
        <span className="between">
          <span className="line" aria-hidden="true" />
          {item.duration && <small>{item.duration}</small>}
          {item.stops && <small>{item.stops}</small>}
        </span>
        <span className="end arrive">
          <span className="time">{item.arrive}</span>
          <small>{item.destination}</small>
        </span>
      </div>
      {item.detail && <p>{item.detail}</p>}
      <Source item={item} />
    </div>
  );
}

/** A page worth opening: the whole tile is the link, its site above its title. */
function LinkItem({ item }: { item: CardItem }) {
  const href = item.source ? safeUrl(item.source) : undefined;
  const inner = (
    <>
      <small className="site">{item.site ?? item.source}</small>
      <strong>{item.title}</strong>
      {item.detail && <p>{item.detail}</p>}
    </>
  );
  return href ? (
    <a className="link-tile" href={href} target="_blank" rel="noopener noreferrer">
      {inner}
    </a>
  ) : (
    <div className="link-tile">{inner}</div>
  );
}

function PlainItem({ card, item }: { card: Card; item: CardItem }) {
  return (
    <>
      {card.kind === "agenda" && <span className="card-when">{item.when}</span>}
      <div className="card-body">
        <Head item={item} />
        {item.detail && <p>{item.detail}</p>}
        {item.where && <small>{item.where}</small>}
        <Source item={item} />
      </div>
    </>
  );
}

/**
 * Cards a reply showed (spec §10.3, ADR 0042): options to pick from, a list, an agenda, products,
 * an event, flights or trains, and links. Every field is plain text (React escapes it); a source
 * is a web address only, shown as its site. Picking an option or a trip puts it in the composer,
 * for the user to send or change.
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
                {card.kind === "event" ? (
                  <EventItem item={item} />
                ) : card.kind === "trips" ? (
                  <TripItem item={item} />
                ) : card.kind === "links" ? (
                  <LinkItem item={item} />
                ) : (
                  <PlainItem card={card} item={item} />
                )}
                {(card.kind === "options" || card.kind === "trips") && (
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
