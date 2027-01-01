(() => {
    const notificationSelector = '[data-notification]';
    const closeSelector = '[data-notification-close]';
    const dismissalDuration = 350;

    function dismissNotification(notification) {
        if (notification.dataset.dismissed === 'true') {
            return;
        }

        notification.dataset.dismissed = 'true';
        // A fixed starting height lets the closing animation shrink it smoothly.
        notification.style.height = `${notification.offsetHeight}px`;
        notification.classList.add('is-dismissing');

        window.setTimeout(() => {
            notification.remove();
        }, dismissalDuration);
    }

    function initializeNotification(notification) {
        const duration = Number(notification.dataset.notificationDuration) || 15000;
        const closeButton = notification.querySelector(closeSelector);

        notification.style.setProperty('--notification-duration', `${duration}ms`);

        let remaining = duration;
        let startedAt = 0;
        let timer = null;

        const pause = () => {
            if (timer === null) return;
            window.clearTimeout(timer);
            timer = null;
            remaining -= Date.now() - startedAt;
        };

        // Do not close a message while it is being read or used.
        const resume = () => {
            if (timer !== null || notification.matches(':hover, :focus-within')) return;
            startedAt = Date.now();
            timer = window.setTimeout(() => dismissNotification(notification), Math.max(0, remaining));
        };

        notification.addEventListener('mouseenter', pause);
        notification.addEventListener('mouseleave', resume);
        notification.addEventListener('focusin', pause);
        // The focus has not moved yet while this event runs.
        notification.addEventListener('focusout', () => window.setTimeout(resume));
        closeButton?.addEventListener('click', () => {
            pause();
            dismissNotification(notification);
        });
        resume();
    }

    function initializeNotifications() {
        document.querySelectorAll(notificationSelector).forEach(initializeNotification);
    }

    window.showNotification = ({ message, type = 'success', icon = 'bi-check-circle-fill' }) => {
        let container = document.querySelector('.site-notifications');
        if (!container) {
            container = document.createElement('div');
            container.className = 'site-notifications';
            container.setAttribute('aria-live', 'polite');
            container.setAttribute('aria-atomic', 'false');
            document.body.appendChild(container);
        }

        while (container.querySelectorAll(notificationSelector).length >= 3) {
            container.querySelector(notificationSelector)?.remove();
        }

        const notification = document.createElement('div');
        notification.className = `site-notification notification--${type}`;
        notification.dataset.notification = '';
        notification.dataset.notificationDuration = '15000';
        notification.setAttribute('role', 'alert');

        const content = document.createElement('div');
        content.className = 'notification-content';
        const iconElement = document.createElement('i');
        iconElement.className = `bi ${icon}`;
        iconElement.setAttribute('aria-hidden', 'true');
        const text = document.createElement('span');
        text.textContent = message;
        content.append(iconElement, text);

        const closeButton = document.createElement('button');
        closeButton.className = 'notification-close';
        closeButton.type = 'button';
        closeButton.dataset.notificationClose = '';
        closeButton.setAttribute('aria-label', 'Dismiss notification');
        closeButton.innerHTML = '<i class="bi bi-x-lg" aria-hidden="true"></i>';

        const progress = document.createElement('span');
        progress.className = 'notification-progress';
        progress.setAttribute('aria-hidden', 'true');

        notification.append(content, closeButton, progress);
        container.appendChild(notification);
        initializeNotification(notification);
    };

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initializeNotifications, { once: true });
    } else {
        initializeNotifications();
    }
})();

// The search bar under the header.
(() => {
    const toggle = document.querySelector('[data-search-toggle]');
    const search = document.getElementById('header-search');
    if (!toggle || !search) return;

    const setOpen = (open) => {
        search.hidden = !open;
        toggle.setAttribute('aria-expanded', String(open));
        if (open) search.elements.q.select();
    };

    toggle.addEventListener('click', () => setOpen(search.hidden));
    document.addEventListener('click', (event) => {
        if (!search.hidden && !search.contains(event.target) && !toggle.contains(event.target)) setOpen(false);
    });
    document.addEventListener('keydown', (event) => {
        if (event.key !== 'Escape' || search.hidden) return;
        setOpen(false);
        toggle.focus();
    });
})();
