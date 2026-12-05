// 作品・実績ハブ: works/data.json を読み込んでカードを描画する
(function () {
    'use strict';

    const DATA_URL = 'data.json';
    const ALL_CATEGORY = 'all';
    const DEFAULT_DESCRIPTION = '作ったもの、やったこと、実績、資格をまとめています。';

    const state = {
        categories: [],
        items: [],
        activeCategory: ALL_CATEGORY
    };

    const els = {};

    document.addEventListener('DOMContentLoaded', init);

    function init() {
        els.filters = document.getElementById('worksFilters');
        els.grid = document.getElementById('worksGrid');
        els.title = document.getElementById('worksSectionTitle');
        els.description = document.getElementById('worksDescription');
        els.count = document.getElementById('worksCount');
        loadWorks();
    }

    async function loadWorks() {
        try {
            const res = await fetch(DATA_URL, { cache: 'no-store' });
            if (!res.ok) throw new Error('HTTP ' + res.status);

            const data = await res.json();
            state.categories = Array.isArray(data.categories) ? data.categories : [];
            state.items = Array.isArray(data.items) ? data.items : [];

            renderFilters();
            renderCards();
        } catch (error) {
            console.error('作品・実績の読み込みに失敗しました:', error);
            if (els.grid) {
                els.grid.innerHTML = '<p class="works-empty">作品・実績を読み込めませんでした。時間をおいて再度お試しください。</p>';
            }
            if (els.count) els.count.textContent = '';
            if (els.title) els.title.textContent = '作品・実績';
            if (els.description) els.description.textContent = '';
        }
    }

    function getCategory(id) {
        return state.categories.find(category => category.id === id);
    }

    function countFor(id) {
        if (id === ALL_CATEGORY) return state.items.length;
        return state.items.filter(item => item.category === id).length;
    }

    function renderFilters() {
        if (!els.filters) return;

        const options = [{ id: ALL_CATEGORY, label: 'すべて' }, ...state.categories];
        els.filters.innerHTML = options.map(option => {
            const isActive = option.id === state.activeCategory;
            return `
                <button type="button"
                    class="works-filter${isActive ? ' is-active' : ''}"
                    data-category="${escapeHtml(option.id)}"
                    aria-pressed="${isActive}">
                    ${escapeHtml(option.label)}
                    <span class="works-filter-count">${countFor(option.id)}</span>
                </button>
            `;
        }).join('');

        els.filters.querySelectorAll('.works-filter').forEach(button => {
            button.addEventListener('click', () => {
                state.activeCategory = button.dataset.category;
                renderFilters();
                renderCards();
            });
        });
    }

    function renderCards() {
        if (!els.grid) return;

        const current = state.activeCategory === ALL_CATEGORY ? null : getCategory(state.activeCategory);
        const visible = state.activeCategory === ALL_CATEGORY
            ? state.items.slice()
            : state.items.filter(item => item.category === state.activeCategory);

        visible.sort(sortItems);

        if (els.title) els.title.textContent = current ? current.label : 'すべて';
        if (els.description) {
            els.description.textContent = current ? (current.description || '') : DEFAULT_DESCRIPTION;
        }
        if (els.count) els.count.textContent = `${visible.length}件`;

        if (visible.length === 0) {
            els.grid.innerHTML = '<p class="works-empty">このカテゴリの項目はまだありません。</p>';
            return;
        }

        els.grid.innerHTML = visible.map(renderCard).join('');
    }

    function sortItems(a, b) {
        const dateA = a.date || '';
        const dateB = b.date || '';
        if (dateA !== dateB) return dateB.localeCompare(dateA);
        return String(a.id || '').localeCompare(String(b.id || ''));
    }

    function renderCard(item) {
        const category = getCategory(item.category);
        const categoryLabel = category ? category.label : item.category;
        const href = (item.href || '').trim();
        const isPending = !href || href === '#';
        const isExternal = /^https?:\/\//i.test(href);
        const tags = Array.isArray(item.tags) ? item.tags : [];
        const linkLabel = item.linkLabel || (isExternal ? 'サイトを見る' : '詳細を見る');
        const classNames = ['work-card'];

        if (isPending) classNames.push('is-pending');
        if (category) classNames.push(`work-card--${category.id}`);

        const body = `
            <div class="work-card-top">
                <span class="work-badge">${escapeHtml(categoryLabel)}</span>
                ${item.date ? `<time class="work-date" datetime="${escapeHtml(item.date)}">${escapeHtml(formatDate(item.date))}</time>` : ''}
            </div>
            <h3>${escapeHtml(item.title || '')}</h3>
            <p>${escapeHtml(item.summary || '')}</p>
            ${tags.length ? `<ul class="work-tags">${tags.map(tag => `<li>${escapeHtml(tag)}</li>`).join('')}</ul>` : ''}
            <div class="work-card-footer">
                ${isPending
                    ? '<span class="work-pending">詳細ページ準備中</span>'
                    : `<span class="work-card-more">${escapeHtml(linkLabel)} →</span>`}
            </div>
        `;

        const inner = isPending
            ? `<div class="work-card-inner">${body}</div>`
            : `<a class="work-card-inner" href="${escapeHtml(href)}"${isExternal ? ' target="_blank" rel="noopener noreferrer"' : ''}>${body}</a>`;

        return `<article class="${classNames.join(' ')}" data-category="${escapeHtml(item.category || '')}">${inner}</article>`;
    }

    function formatDate(date) {
        return String(date).replace(/-/g, '.');
    }

    function escapeHtml(value) {
        return String(value == null ? '' : value).replace(/[&<>"']/g, char => ({
            '&': '&amp;',
            '<': '&lt;',
            '>': '&gt;',
            '"': '&quot;',
            "'": '&#39;'
        }[char]));
    }
})();
