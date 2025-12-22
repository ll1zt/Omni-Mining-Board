function miningApp(initialShortcuts) {
    return {
        items: [], loading: false, currentTab: 'pending', currentLang: 'all', focusMode: false, focusIndex: 0, page: 1, hasMore: true,
        showMeaningModal: false, activeMeaningItem: null, showSettingsModal: false, settings: {}, defaults: {},
        config: initialShortcuts,
        // Settings UI state
        editingPromptLang: 'ja',
        availableLangs: [
            {code: 'ja', label: 'Japanese'},
            {code: 'en', label: 'English'}
        ],

        initApp() {
            this.fetchItems(); this.fetchSettings();
            setInterval(() => {
                if (this.currentTab === 'pending' && this.items.some(i => i.status === 'queued' || i.status === 'processing')) this.fetchItems(false, true);
            }, 3000);
        },
        
        // Helpers
        get enabledLangs() {
            const enabled = (this.settings.ENABLED_LANGUAGES || '').split(',').filter(Boolean);
            return this.availableLangs.filter(l => enabled.includes(l.code));
        },
        
        toggleLang(code) {
            let current = (this.settings.ENABLED_LANGUAGES || '').split(',').filter(Boolean);
            if (current.includes(code)) {
                current = current.filter(c => c !== code);
            } else {
                current.push(code);
            }
            this.settings.ENABLED_LANGUAGES = current.join(',');
        },

        async switchTab(tab) { this.currentTab = tab; this.items = []; this.page = 1; this.hasMore = true; await this.fetchItems(); },
        async switchLang(lang) { this.currentLang = lang; this.items = []; this.page = 1; this.hasMore = true; await this.fetchItems(); },
        async refreshItems() { this.items = []; this.page = 1; this.hasMore = true; await this.fetchItems(); },
        async loadMore() { if (!this.loading && this.hasMore) { this.page++; await this.fetchItems(true, false); } },
        async fetchItems(showLoading = true, isPolling = false) {
            if (showLoading && !isPolling) this.loading = true;
            try {
                const res = await fetch(`/api/items?status=${this.currentTab}&lang=${this.currentLang}&page=${this.page}&limit=20`);
                const newItems = await res.json();
                if (newItems.length < 20) this.hasMore = false;
                
                if (isPolling) {
                    newItems.forEach(newItem => {
                        const idx = this.items.findIndex(i => i.id === newItem.id);
                        if (idx !== -1) this.items[idx] = { ...this.items[idx], ...newItem };
                        else if (this.page === 1) this.items.unshift(newItem);
                    });
                } else {
                    if (this.page === 1) this.items = newItems;
                    else this.items = [...this.items, ...newItems];
                }
            } catch (e) { console.error(e); } finally { this.loading = false; }
        },
        async archiveItem(id) {
            const card = document.getElementById('card-' + id);
            if (card) card.classList.add('fade-out');
            
            // 乐观更新：先在前端移除，再发请求
            setTimeout(async () => { 
                const idx = this.items.findIndex(i => i.id === id);
                if (idx !== -1) this.items.splice(idx, 1); 
                
                // Zen Mode 逻辑修正
                if (this.focusMode) {
                    // 修正索引防止越界
                    if (this.focusIndex >= this.items.length) {
                        this.focusIndex = Math.max(0, this.items.length - 1);
                    }
                    // 如果当前页空了，且还有更多数据，自动加载下一页
                    if (this.items.length === 0 && this.hasMore) {
                        await this.loadMore();
                        this.focusIndex = 0; // 重置索引到第一个
                    }
                }
            }, 300);
            
            await fetch(`/api/archive/${id}`, { method: 'POST' });
        },
        async deleteItem(id) {
            document.getElementById('card-' + id)?.classList.add('fade-out');
            setTimeout(() => { const idx = this.items.findIndex(i => i.id === id); if (idx !== -1) this.items.splice(idx, 1); }, 300);
            await fetch(`/api/delete/${id}`, { method: 'DELETE' });
        },
        async regenerateItem(item) { try { await fetch(`/api/regenerate/${item.id}`, { method: 'POST' }); await this.fetchItems(false, true); } catch (e) { console.error(e); } },
        async cleanupArchived() {
            if (confirm("Delete all archived items older than 30 days?")) {
                const res = await fetch('/api/cleanup?days=30', { method: 'POST' });
                const data = await res.json();
                alert(`Cleaned up ${data.deleted_count} items.`);
                if (this.currentTab === 'archived') this.refreshItems();
            }
        },
        openMeaningModal(item) { this.activeMeaningItem = item; this.showMeaningModal = true; },
        closeMeaningModal() { this.showMeaningModal = false; this.activeMeaningItem = null; },
        renderMarkdown(text) { return marked.parse(text || ''); },
        enterFocusMode() { if (this.items.length > 0) { this.focusMode = true; this.focusIndex = 0; document.body.style.overflow = 'hidden'; } },
        exitFocusMode() { this.focusMode = false; this.showMeaningModal = false; document.body.style.overflow = ''; },
        async fetchSettings() {
            const res = await fetch('/api/settings');
            const data = await res.json();
            this.settings = { ...data.current };
            this.defaults = data.defaults;
        },
        async saveSettings() {
            const res = await fetch('/api/settings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ settings: this.settings }) });
            if (res.ok) { this.closeSettingsModal(); window.location.reload(); }
        },
        resetSettings() { if(confirm("Reset all settings?")) { this.settings = { ...this.defaults }; } },
        openSettingsModal() { this.showSettingsModal = true; },
        closeSettingsModal() { this.showSettingsModal = false; },
        handleKeydown(e) {
            if (!this.focusMode && this.config.zen.includes(e.key)) { if (this.currentTab === 'pending' && this.items.length > 0) this.enterFocusMode(); return; }
            if (!this.focusMode) return;
            if (this.showMeaningModal || this.showSettingsModal) {
                if (e.key === 'Escape') { this.closeMeaningModal(); this.closeSettingsModal(); return; }
            }
            if (e.key === 'Escape' || this.config.zen.includes(e.key)) this.exitFocusMode();
            if (this.config.next.includes(e.key)) { if (this.focusIndex < this.items.length - 1) this.focusIndex++; }
            if (this.config.prev.includes(e.key)) { if (this.focusIndex > 0) this.focusIndex--; }
            if (this.config.archive.includes(e.key)) { if (this.items[this.focusIndex]) this.archiveItem(this.items[this.focusIndex].id); }
        },
        formatDate(dateStr) {
            if (!dateStr) return '';
            const date = new Date(dateStr.replace(' ', 'T') + 'Z');
            const months = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
            return `${months[date.getMonth()]} ${date.getDate()} • ${date.getHours().toString().padStart(2, '0')}:${date.getMinutes().toString().padStart(2, '0')}`;
        }
    }
}