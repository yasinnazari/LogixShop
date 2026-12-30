document.addEventListener('DOMContentLoaded', () => {
    const page = document.querySelector('[data-cart-page]');
    const content = page?.querySelector('[data-cart-content]');
    const heading = page?.querySelector('[data-cart-heading]');
    const status = page?.querySelector('[data-cart-status]');

    if (!page || !content || !heading || !status) return;

    let isBusy = false;

    const notify = (message, type, icon) => window.showNotification?.({ message, type, icon });
    const notifyError = (message) => notify(message, 'error', 'bi-exclamation-circle-fill');

    // Prices and totals always come from the server, so redraw from its HTML instead of adding up here.
    const refresh = async (fallbackFocus = null) => {
        const response = await fetch(window.location.pathname, { cache: 'no-store' });
        const html = new DOMParser().parseFromString(await response.text(), 'text/html');
        const fresh = html.querySelector('[data-cart-content]');
        if (!response.ok || !fresh) {
            // For example the session ended and the response is the login page.
            window.location.reload();
            return;
        }

        const hadFocus = content.contains(document.activeElement);
        const key = document.activeElement?.dataset?.key;
        content.replaceChildren(...fresh.childNodes);

        if (hadFocus || fallbackFocus) {
            const same = key && content.querySelector(`[data-key="${key}"]:not(:disabled)`);
            // At a limit the used button is disabled, so move to its neighbour in the same control.
            const neighbour = key && content.querySelector(`[data-key="${key}"]`)
                ?.parentElement.querySelector('button:not(:disabled)');
            (same || neighbour || fallbackFocus || heading).focus({ preventScroll: true });
        }

        const total = content.querySelector('[data-cart-total]');
        status.textContent = total ? `Cart updated. Total ${total.textContent}` : 'Your cart is empty.';
    };

    const send = async (url, values = {}, fallbackFocus = null) => {
        if (isBusy) return;
        isBusy = true;
        content.setAttribute('aria-busy', 'true');

        try {
            const response = await fetch(url, {
                method: 'POST',
                headers: { Accept: 'application/json', 'X-CSRFToken': page.dataset.csrfToken },
                body: new URLSearchParams(values),
            });

            if (response.status === 401) {
                window.location.reload();
                return;
            }

            const isJson = response.headers.get('content-type')?.includes('application/json');
            const data = isJson ? await response.json() : {};
            if (response.ok) {
                document.dispatchEvent(new CustomEvent('cart:updated', { detail: { cart: data, source: 'page' } }));
            } else {
                notifyError(data.error || 'Your cart could not be updated. Please try again.');
            }
            await refresh(fallbackFocus);
        } catch (error) {
            notifyError('Your cart could not be updated. Please check your connection.');
            // Undo a tick that the server never received.
            content.querySelectorAll('[data-cart-select]').forEach((box) => { box.checked = box.defaultChecked; });
        } finally {
            isBusy = false;
            content.removeAttribute('aria-busy');
        }
    };

    content.addEventListener('click', (event) => {
        const button = event.target.closest('button');
        if (!button) return;

        if (button.dataset.cartUnavailable) {
            notify(button.dataset.cartUnavailable, 'info', 'bi-info-circle-fill');
        } else if (button.dataset.cartQuantity) {
            send(button.parentElement.dataset.url, { quantity: button.dataset.cartQuantity });
        } else if ('cartRemove' in button.dataset) {
            send(button.dataset.url, {}, heading);
        }
    });

    content.addEventListener('change', (event) => {
        const box = event.target.closest('[data-cart-select]');
        if (!box) return;
        if (isBusy) {
            box.checked = !box.checked;
            return;
        }
        send(box.dataset.url, { selected: String(box.checked) });
    });

    // The header preview can remove products while this page is open.
    document.addEventListener('cart:updated', ({ detail }) => {
        if (detail.source === 'preview') refresh().catch(() => window.location.reload());
    });
});
