// jsdom ignores `inert`; a browser never moves focus into an inert subtree (an app behind an
// open panel). Every web test runs with this, so focus lands where it would in a browser.
const realFocus = HTMLElement.prototype.focus;
HTMLElement.prototype.focus = function (this: HTMLElement, options?: FocusOptions) {
  if (this.closest("[inert]") === null) realFocus.call(this, options);
};

export {};
