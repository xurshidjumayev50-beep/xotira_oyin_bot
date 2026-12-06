document.addEventListener('DOMContentLoaded', () => {
  const loginForm = document.getElementById('adminLoginForm');
  const passwordInput = document.getElementById('adminPassword');
  const settings = document.getElementById('adminSettings');
  const modelInput = document.getElementById('adminModel');
  const promptInput = document.getElementById('adminSystemPrompt');
  const status = document.getElementById('adminStatus');
  const keyStatus = document.getElementById('geminiKeyStatus');

  function showStatus(message, isError = false) {
    status.textContent = message;
    status.classList.toggle('error', isError);
  }

  async function loadSettings() {
    const response = await fetch('/api/admin/settings');
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Sozlamalarni yuklab bo‘lmadi.');
    modelInput.value = data.model;
    promptInput.value = data.system_prompt;
    keyStatus.textContent = data.gemini_key_configured
      ? 'Gemini server kaliti sozlangan'
      : 'Gemini server kaliti sozlanmagan';
    loginForm.hidden = true;
    settings.hidden = false;
  }

  loginForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    try {
      const response = await fetch('/api/admin/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: passwordInput.value })
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Admin tizimiga kirib bo‘lmadi.');
      passwordInput.value = '';
      await loadSettings();
      showStatus('Admin sifatida kirdingiz.');
    } catch (error) {
      showStatus(error.message, true);
    }
  });

  document.getElementById('saveAdminSettings').addEventListener('click', async () => {
    try {
      const response = await fetch('/api/admin/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model: modelInput.value, system_prompt: promptInput.value })
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Sozlamalarni saqlab bo‘lmadi.');
      showStatus('Sozlamalar saqlandi.');
    } catch (error) {
      showStatus(error.message, true);
    }
  });

  document.getElementById('testGeminiKey').addEventListener('click', async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    showStatus('Server kaliti tekshirilmoqda...');
    try {
      const response = await fetch('/api/test-key', { method: 'POST' });
      const data = await response.json();
      if (!response.ok || !data.valid) throw new Error(data.error || 'Kalit yaroqsiz.');
      showStatus(data.message || 'Gemini kaliti ishlayapti.');
    } catch (error) {
      showStatus(error.message, true);
    } finally {
      button.disabled = false;
    }
  });

  document.getElementById('adminLogout').addEventListener('click', async () => {
    await fetch('/api/admin/logout', { method: 'POST' });
    settings.hidden = true;
    loginForm.hidden = false;
    showStatus('Admin sessiyasi yopildi.');
  });
});