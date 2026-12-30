/* TEMPORARY: tries ten looks on the dashboard header. It runs only on localhost.
   To remove it, delete theme-lab.js, theme-lab.css and their two tags in
   auth/dashboard.html and auth/admin_panel.html. */
(() => {
    const banner = document.querySelector('.dashboard-banner');
    if (!banner || !['localhost', '127.0.0.1'].includes(window.location.hostname)) return;

    const NAVY = '#17105F';
    const BLUE = '#4246E8';
    const SKY = '#8FB1FB';
    const PALE = '#C7D4FC';
    const CORAL = '#FF8B7B';

    const svg = (viewBox, body, fit = 'xMaxYMid meet') => `<svg viewBox="${viewBox}" preserveAspectRatio="${fit}" aria-hidden="true">${body}</svg>`;

    /* A cube seen from above. x, y is its top corner and s its edge. */
    const cube = (x, y, s, [top, left, right]) => {
        const w = s * 0.866;
        const h = s / 2;
        return `<path fill="${top}" d="M${x} ${y}l${w} ${h}-${w} ${h}-${w}-${h}z"/>`
            + `<path fill="${left}" d="M${x - w} ${y + h}l${w} ${h}v${s}l-${w}-${h}z"/>`
            + `<path fill="${right}" d="M${x + w} ${y + h}l-${w} ${h}v${s}l${w}-${h}z"/>`;
    };
    const cylinder = (x, y, r, height, [top, from, to], id) => `
        <linearGradient id="${id}"><stop stop-color="${from}"/><stop offset="1" stop-color="${to}"/></linearGradient>
        <path fill="url(#${id})" d="M${x - r} ${y}v${height}a${r} ${r / 2} 0 0 0 ${2 * r} 0v-${height}z"/>
        <ellipse cx="${x}" cy="${y}" rx="${r}" ry="${r / 2}" fill="${top}"/>`;
    const ball = (x, y, r, [light, mid, dark], id) => `
        <radialGradient id="${id}" cx=".35" cy=".28" r=".8"><stop stop-color="${light}"/><stop offset=".5" stop-color="${mid}"/><stop offset="1" stop-color="${dark}"/></radialGradient>
        <circle cx="${x}" cy="${y}" r="${r}" fill="url(#${id})"/>`;

    const waves = () => {
        let lines = '';
        for (let i = 0; i < 54; i += 1) {
            const k = i / 53;
            let d = '';
            for (let x = 0; x <= 500; x += 10) {
                const t = x / 500;
                const y = 130 + (k - 0.5) * 230 * Math.sin(t * 4.4 + 0.5) + Math.sin(t * 5 + k * 2.4) * 58 * t;
                d += `${x ? 'L' : 'M'}${x} ${y.toFixed(1)}`;
            }
            lines += `<path d="${d}" opacity="${(0.3 + 0.7 * k).toFixed(2)}"/>`;
        }
        return `<linearGradient id="lab-wave" gradientUnits="userSpaceOnUse" x2="500"><stop stop-color="${BLUE}" stop-opacity="0"/><stop offset=".35" stop-color="#6F8BFF"/><stop offset=".75" stop-color="${CORAL}"/><stop offset="1" stop-color="#FFD3CB"/></linearGradient><g fill="none" stroke="url(#lab-wave)" stroke-width="1.1">${lines}</g>`;
    };

    const looks = {
        shapes3d: ['3D Shapes', () => svg('0 0 460 270',
            cylinder(92, 118, 38, 92, [PALE, SKY, BLUE], 'lab-c1')
            + cube(212, 82, 78, [PALE, SKY, BLUE])
            + cube(212, 18, 40, ['#FFC4BB', CORAL, '#E2604F'])
            + `<linearGradient id="lab-t" x2="1" y2="1"><stop stop-color="#FFC4BB"/><stop offset="1" stop-color="#D9503F"/></linearGradient>
               <ellipse cx="374" cy="196" rx="56" ry="38" fill="none" stroke="url(#lab-t)" stroke-width="26"/>
               <path d="M322 184a56 38 0 0 1 82-22" fill="none" stroke="#fff" stroke-opacity=".45" stroke-width="5" stroke-linecap="round"/>`
            + ball(352, 78, 40, ['#fff', SKY, BLUE], 'lab-b1')
            + ball(136, 226, 20, ['#FFE1DC', CORAL, '#D9503F'], 'lab-b2'))],
        geometric: ['Geometric', () => svg('0 0 360 240', `
            <path fill="${BLUE}" d="M0 240V120a120 120 0 0 1 120 120z"/>
            <path fill="${NAVY}" d="M120 0h120v120a120 120 0 0 1-120-120z"/>
            <circle cx="180" cy="180" r="60" fill="${CORAL}"/>
            <path fill="${PALE}" d="M240 120h120v120H240z"/>
            <path fill="${BLUE}" d="M240 120a60 60 0 0 1 120 0z"/>`, 'xMaxYMax meet')],
        organic: ['Organic', () => svg('0 0 620 260', `
            <path fill="${PALE}" d="M196 260c-34-62 6-96 66-104 74-10 60-96 150-124 78-24 150 4 208-32v260z"/>
            <path fill="${SKY}" d="M306 260c-22-46 22-74 72-78 66-6 58-78 128-92 48-10 78 12 114 2v168z"/>
            <path fill="${BLUE}" d="M420 260c-10-44 30-56 68-62 52-8 48-60 94-68 16-2 28 2 38 4v126z"/>
            <path fill="${CORAL}" d="M338 66c22-22 58-12 62 16 4 30-20 44-46 40-30-4-38-34-16-56z"/>
            <path fill="${NAVY}" d="M556 208c18-14 42-6 44 14s-16 30-34 26c-20-4-28-26-10-40z"/>`, 'none')],
        ai: ['AI Visual', () => svg('0 0 500 260', waves(), 'none')],
        line: ['Line Icons', () => svg('0 0 400 190', `<g fill="none" stroke="#0B0B23" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">
            <path d="M20 70h88l10 104H10zM42 88V58a22 22 0 0 1 44 0v30"/>
            <path stroke="${BLUE}" d="m146 114 54-22 54 22v54l-54 22-54-22zM146 114l54 22 54-22M200 136v54M173 103l54 22"/>
            <path d="M168 14h44l32 32-40 40-36-36z"/><circle cx="183" cy="29" r="5"/>
            <path stroke="${CORAL}" d="M286 96h104v74H286zM286 118h104M302 150h26"/>
            <path d="M338 70c-24-15-34-25-34-38a17 17 0 0 1 34-6 17 17 0 0 1 34 6c0 13-10 23-34 38z"/></g>`)],
        soft3d: ['Soft 3D', () => svg('0 0 430 270', `
            <defs>
                <linearGradient id="lab-s1" x2=".7" y2="1"><stop stop-color="#8C90FF"/><stop offset="1" stop-color="#3A3EDB"/></linearGradient>
                <linearGradient id="lab-s2" x2=".7" y2="1"><stop stop-color="#FFB9AE"/><stop offset="1" stop-color="#F5705E"/></linearGradient>
                <linearGradient id="lab-s3" x2=".5" y2="1"><stop stop-color="#fff"/><stop offset="1" stop-color="#C3CEF8"/></linearGradient>
                <filter id="lab-blur" x="-30%" y="-100%" width="160%" height="300%"><feGaussianBlur stdDeviation="9"/></filter>
                <filter id="lab-glow" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="7"/></filter>
            </defs>
            <g fill="${NAVY}" opacity=".26" filter="url(#lab-blur)"><ellipse cx="190" cy="240" rx="86" ry="11"/><ellipse cx="334" cy="242" rx="58" ry="10"/><ellipse cx="66" cy="240" rx="36" ry="8"/></g>
            <path d="M152 92V70a38 38 0 0 1 76 0v22" fill="none" stroke="#2E32C4" stroke-width="13" stroke-linecap="round"/>
            <path fill="url(#lab-s1)" d="M130 82h120a18 18 0 0 1 18 16l12 118a20 20 0 0 1-20 22H120a20 20 0 0 1-20-22l12-118a18 18 0 0 1 18-16z"/>
            <path d="M128 104l-9 92" stroke="#fff" stroke-opacity=".55" stroke-width="12" stroke-linecap="round" filter="url(#lab-glow)"/>
            <circle cx="152" cy="106" r="6" fill="#23269F"/><circle cx="228" cy="106" r="6" fill="#23269F"/>
            <rect x="284" y="152" width="100" height="86" rx="18" fill="url(#lab-s2)"/><rect x="276" y="134" width="116" height="34" rx="14" fill="#FF9D8F"/>
            <rect x="323" y="134" width="22" height="104" rx="4" fill="url(#lab-s3)"/>
            <path fill="none" stroke="url(#lab-s3)" stroke-width="12" stroke-linejoin="round" d="M334 130c-34 2-42-34-20-34 14 0 20 18 20 34zm0 0c34 2 42-34 20-34-14 0-20 18-20 34z"/>
            ${ball(66, 204, 34, ['#fff', '#D5DDFB', '#9DB0F0'], 'lab-b3')}${ball(318, 46, 20, ['#FFE7E3', CORAL, '#E8604F'], 'lab-b4')}`)],
        editorial: ['Editorial', () => ''],
        modular: ['Modular Grid', () => ''],
        oversized: ['Big Type', () => ''],
        asymmetric: ['Asymmetric', () => ''],
    };

    const art = document.createElement('div');
    art.className = 'lab-art';
    banner.append(art);

    // The big type look sizes the name by how many letters it has.
    const name = banner.querySelector('h1 span');
    banner.style.setProperty('--letters', String(Math.max(name.textContent.trim().length, 4)));

    const bar = document.createElement('div');
    bar.className = 'lab-bar';
    bar.setAttribute('role', 'group');
    bar.setAttribute('aria-label', 'Header look');

    const apply = (key) => {
        const look = looks[key];
        if (look) banner.dataset.look = key;
        else delete banner.dataset.look;
        art.innerHTML = look ? look[1]() : '';
        bar.querySelectorAll('button').forEach((button) => button.setAttribute('aria-pressed', String(button.dataset.key === (look ? key : ''))));
        try { localStorage.setItem('theme-lab', look ? key : ''); } catch (error) { /* The choice is just not remembered. */ }
    };

    [['', 'Current'], ...Object.entries(looks).map(([key, [label]], index) => [key, `${index + 1}. ${label}`])].forEach(([key, label]) => {
        const button = document.createElement('button');
        button.type = 'button';
        button.dataset.key = key;
        button.textContent = label;
        button.addEventListener('click', () => apply(key));
        bar.append(button);
    });
    document.body.append(bar);

    let saved = '';
    try { saved = localStorage.getItem('theme-lab') || ''; } catch (error) { /* Start with the current look. */ }
    apply(saved);
})();
