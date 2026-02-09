import os
import json
import glob
import asyncio
import aiohttp
from datetime import datetime
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pathlib import Path
from typing import Dict, List
import docx  # Для чтения DOCX
from config import DEEPSEEK_API_KEY, DEEPSEEK_URL

app = FastAPI(title="Проверка работ студентов")

DATA_FOLDER = "data/data_files"
RESULTS_FOLDER = "results"
LOGS_FOLDER = "logs"  # Папка для логов текстов
os.makedirs(RESULTS_FOLDER, exist_ok=True)
os.makedirs(LOGS_FOLDER, exist_ok=True)

# ===================== DEEPSEEK API (БЕСПЛАТНО) =====================

print("🚀 Используется DeepSeek API (бесплатно)")

# ===================== ЧИТАТЕЛЬ ФАЙЛОВ =====================
class FileReader:
    """Читает текст из разных форматов файлов"""
    
    @staticmethod
    def read_file(file_path: str, max_length: int = 5000) -> str:
        """Читает текст из файла с ограничением длины"""
        try:
            filename = os.path.basename(file_path)
            
            if filename.endswith('.txt'):
                return FileReader._read_txt(file_path, max_length)
            
            elif filename.endswith(('.docx', '.doc')):
                return FileReader._read_docx(file_path, max_length)
            
            else:
                return f"[Формат не поддерживается: {Path(file_path).suffix}. Установите библиотеки для чтения PDF/PPTX]"
                
        except Exception as e:
            return f"[Ошибка чтения файла {filename}: {str(e)[:100]}]"
    
    @staticmethod
    def _read_txt(file_path: str, max_length: int) -> str:
        """Чтение текстового файла"""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read(max_length)
                if len(content) == max_length:
                    content += "... (текст обрезан)"
                return content
        except Exception as e:
            return f"[Ошибка чтения TXT: {str(e)}]"
    
    @staticmethod
    def _read_docx(file_path: str, max_length: int = 15000) -> str:
        """Чтение DOCX файла ВСЕГО текста, включая начало"""
        try:
            doc = docx.Document(file_path)
            all_text_parts = []
            total_paragraphs = len(doc.paragraphs)
            
            print(f"    📊 Всего параграфов в DOCX: {total_paragraphs}")
            
            # 1. Собираем ВСЕ параграфы
            for i, para in enumerate(doc.paragraphs):
                text = para.text.strip()
                if text:  # Только непустые
                    all_text_parts.append(text)
                    
                    # Показываем первые 5 непустых параграфов для отладки
                    if i < 10:  # Выводим первые 10 параграфов
                        print(f"    Параграф {i+1}: {text[:100]}{'...' if len(text) > 100 else ''}")
            
            # 2. Читаем таблицы
            if doc.tables:
                print(f"    📊 Всего таблиц: {len(doc.tables)}")
                for table_num, table in enumerate(doc.tables[:3]):  # Первые 3 таблицы
                    table_text = f"Таблица {table_num+1}: "
                    for row in table.rows:
                        row_text = " | ".join([cell.text.strip() for cell in row.cells if cell.text.strip()])
                        if row_text:
                            table_text += row_text + "; "
                    if len(table_text) > 50:
                        all_text_parts.append(table_text)
                        print(f"    {table_text[:100]}...")
            
            # 3. Объединяем все
            full_text = "\n".join(all_text_parts)
            
            if len(full_text) > max_length:
                print(f"    ⚠️  Текст обрезан с {len(full_text)} до {max_length} символов")
                full_text = full_text[:max_length] + "... [ТЕКСТ ОБРЕЗАН]"
            
            print(f"    ✅ Итоговая длина текста: {len(full_text)} символов")
            return full_text if full_text else "[Документ пуст или не содержит текста]"
            
        except Exception as e:
            return f"[Ошибка чтения DOCX: {str(e)}]"

# ===================== АНАЛИЗАТОР =====================
class DeepSeekAnalyzer:
    """Анализатор через DeepSeek API"""
    
    def __init__(self, debug: bool = True):
        self.reader = FileReader()
        self.debug = debug
    
    def _save_text_log(self, filename: str, content: str, prompt: str = None):
        """Сохраняет текст и промпт в файл для отладки"""
        try:
            # Создаем уникальное имя файла
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            base_name = Path(filename).stem
            log_filename = f"{base_name}_{timestamp}.log"
            log_path = os.path.join(LOGS_FOLDER, log_filename)
            
            with open(log_path, 'w', encoding='utf-8') as f:
                f.write(f"{'='*80}\n")
                f.write(f"ФАЙЛ: {filename}\n")
                f.write(f"ВРЕМЯ: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
                f.write(f"{'='*80}\n\n")
                
                # Раздел 1: Текст из файла
                f.write(f"{'━'*40} ТЕКСТ ИЗ ФАЙЛА {'━'*40}\n")
                f.write(f"Длина: {len(content)} символов\n")
                f.write(f"{'━'*80}\n")
                f.write(content)
                f.write(f"\n{'━'*80}\n\n")
                
                # Раздел 2: Полный промпт (если есть)
                if prompt:
                    f.write(f"{'━'*40} ПОЛНЫЙ ПРОМПТ {'━'*40}\n")
                    f.write(f"Длина: {len(prompt)} символов\n")
                    f.write(f"{'━'*80}\n")
                    f.write(prompt)
                    f.write(f"\n{'━'*80}\n")
                
                f.write(f"\n{'='*80}\n")
                f.write("КОНЕЦ ЛОГА\n")
                f.write(f"{'='*80}\n")
            
            print(f"💾 Лог сохранен: {log_path}")
            return log_path
            
        except Exception as e:
            print(f"❌ Ошибка сохранения лога: {e}")
            return None
    
    async def analyze_file(self, file_path: str) -> Dict:
        """Анализирует файл через DeepSeek API"""
        try:
            filename = os.path.basename(file_path)
            print(f"\n{'═'*60}")
            print(f"🔍 Анализирую файл: {filename}")
            print(f"{'═'*60}")
            
            # Читаем содержимое файла
            content = self.reader.read_file(file_path, max_length=2000000000)
            
            # =========== ОТЛАДОЧНАЯ ИНФОРМАЦИЯ ===========
            if self.debug:
                print(f"📏 Длина текста: {len(content)} символов")
                print(f"\n📋 ТЕКСТ ИЗ ФАЙЛА (первые 800 символов):")
                print(f"{'─'*80}")
                print(content[:800])
                if len(content) > 800:
                    print(f"... (еще {len(content) - 800} символов)")
                print(f"{'─'*80}")
            # ===========================================
            
            # Если файл не поддерживается
            if content.startswith("[Формат не поддерживается") or content.startswith("[Ошибка"):
                return {
                    "file": filename,
                    "status": "error",
                    "error": content
                }
            
            # Создаем промпт
            prompt = f"""Ты - строгий эксперт городской научно-практической конференции «Инженеры будущего». 
Твоя задача - проверить работу студента на соответствие требованиям конференции.

ФАЙЛ: {filename}
СОДЕРЖАНИЕ РАБОТЫ:
{content}

ОСНОВНЫЕ ТРЕБОВАНИЯ КОНФЕРЕНЦИИ:
1. Тема работы должна соответствовать тематике конференции «Инженеры будущего»
2. Обязательные материалы: презентация + полный текст работы (разные файлы)
3. Должны быть все разделы: оглавление, цели, задачи, основное содержание, выводы, список литературы
4. Должны быть заполненные титульные листы с данными участников и учителей
5. Запрещено: дублирование материалов, пустые разделы, обрывающийся текст, "абракадабра"

ПРОВЕРЬ РАБОТУ ПО СЛЕДУЮЩИМ КРИТЕРИЯМ:

1. СООТВЕТСТВИЕ ТЕМАТИКЕ:
   - Тема соответствует тематике «Инженеры будущего» (ДА/НЕТ/ЧАСТИЧНО)
   - Обоснование:

2. ПОЛНОТА МАТЕРИАЛОВ:
   - Наличие полного текста работы (ДА/НЕТ)
   - Наличие презентации (ДА/НЕТ)
   - Отсутствие дублирования (ДА/НЕТ)
   - Все файлы открываются (ДА/НЕТ)

3. СТРУКТУРА РАБОТЫ:
   - Титульный лист с данными (ДА/НЕТ)
   - Оглавление (ДА/НЕТ)
   - Цели и задачи (ДА/НЕТ)
   - Основное содержание (ДА/НЕТ)
   - Выводы (ДА/НЕТ)
   - Список литературы (ДА/НЕТ)
   - Отсутствие пустых разделов (ДА/НЕТ)

4. КАЧЕСТВО СОДЕРЖАНИЯ:
   - Текст завершен (нет обрывов) (ДА/НЕТ)
   - Отсутствие "абракадабры" (ДА/НЕТ)
   - Логичность изложения (ДА/НЕТ)
   - Соответствие содержания теме (ДА/НЕТ)

5. УЧАСТНИКИ И РУКОВОДИТЕЛИ:
   - Извлеки ВСЕХ участников (студентов) из текста
   - Извлеки ВСЕХ учителей/руководителей из текста
   - Укажи количество участников и учителей

ВЕРНИ ОТВЕТ В СТРОГОМ JSON ФОРМАТЕ (только JSON, без текста до или после):
{{
  "file_name": "{filename}",
  "theme_check": {{
    "matches_conference_theme": "ДА/НЕТ/ЧАСТИЧНО",
    "justification": "текст"
  }},
  "materials_completeness": {{
    "has_full_text": true/false,
    "has_presentation": true/false,
    "no_duplicates": true/false,
    "files_openable": true/false
  }},
  "structure_check": {{
    "title_page": true/false,
    "table_of_contents": true/false,
    "goals_tasks": true/false,
    "main_content": true/false,
    "conclusions": true/false,
    "bibliography": true/false,
    "no_empty_sections": true/false
  }},
  "content_quality": {{
    "text_complete": true/false,
    "no_gibberish": true/false,
    "logical_flow": true/false,
    "content_matches_topic": true/false
  }},
  "participants": {{
    "students": ["ФИО студента 1", "ФИО студента 2", ...],
    "teachers": ["ФИО учителя 1", "ФИО учителя 2", ...],
    "total_students": число,
    "total_teachers": число
  }},
  "total_score": "X/100",
  "critical_issues": ["список критических проблем"],
  "recommendations": ["конкретные рекомендации"],
  "verdict": "ДОПУЩЕН/НЕ ДОПУЩЕН/ТРЕБУЕТСЯ ДОРАБОТКА"
}}

ПРИМЕЧАНИЯ:
- Будь строгим: если чего-то нет в тексте - отмечай как false
- Извлекай ВСЕ имена участников и учителей, которые найдешь в тексте
- Отмечай все недостатки в critical_issues
- Вердикт "ДОПУЩЕН" только если все обязательные требования выполнены"""
            
            # =========== ОТЛАДОЧНАЯ ИНФОРМАЦИЯ ===========
            if self.debug:
                print(f"\n🎯 ПОЛНЫЙ ПРОМПТ (первые 1000 символов):")
                print(f"{'─'*80}")
                print(prompt[:1000])
                if len(prompt) > 1000:
                    print(f"... (еще {len(prompt) - 1000} символов)")
                print(f"{'─'*80}")
                print(f"📊 Всего символов в промпте: {len(prompt)}")
                
                # Сохраняем лог в файл
                log_path = self._save_text_log(filename, content, prompt)
                if log_path:
                    print(f"📁 Полный лог сохранен в: {log_path}")
            # ===========================================
            
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {DEEPSEEK_API_KEY}" if DEEPSEEK_API_KEY else ""
            }
            
            payload = {
                "model": "deepseek-chat",
                "messages": [
                    {"role": "system", "content": "Ты - опытный эксперт научной конференции. Будь строгим, объективным и детальным."},
                    {"role": "user", "content": prompt}
                ],
                "max_tokens": 1500,
                "temperature": 0.2
            }
            
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    DEEPSEEK_URL, 
                    json=payload, 
                    headers=headers,
                    timeout=45
                ) as response:
                    
                    print(f"📡 Статус ответа от DeepSeek: {response.status}")
                    
                    if response.status == 200:
                        result = await response.json()
                        response_text = result['choices'][0]['message']['content']
                        
                        # Пытаемся извлечь JSON
                        import re
                        json_match = re.search(r'\{.*\}', response_text, re.DOTALL)
                        
                        if json_match:
                            try:
                                analysis = json.loads(json_match.group())
                                
                                # =========== ОТЛАДОЧНАЯ ИНФОРМАЦИЯ ===========
                                if self.debug:
                                    print(f"\n✅ Ответ от DeepSeek получен!")
                                    print(f"📊 Длина ответа: {len(response_text)} символов")
                                    print(f"\n📄 JSON-ответ (первые 500 символов):")
                                    print(f"{'─'*80}")
                                    print(json.dumps(analysis, ensure_ascii=False, indent=2)[:500])
                                    print(f"{'─'*80}")
                                # ===========================================
                                
                                return {
                                    "file": filename,
                                    "status": "success",
                                    "analysis": analysis,
                                    "content_preview": content[:300] + "..." if len(content) > 300 else content,
                                    "log_file": log_path if self.debug else None
                                }
                            except json.JSONDecodeError as e:
                                print(f"❌ Ошибка парсинга JSON: {e}")
                                return {
                                    "file": filename,
                                    "status": "error",
                                    "error": f"Ошибка парсинга JSON: {str(e)}",
                                    "raw_response": response_text[:500]
                                }
                        else:
                            print(f"❌ Не найден JSON в ответе")
                            return {
                                "file": filename,
                                "status": "error",
                                "error": "Не найден JSON в ответе",
                                "raw_response": response_text[:500]
                            }
                    else:
                        error_text = await response.text()
                        print(f"❌ Ошибка API: {response.status}")
                        print(f"Детали: {error_text[:200]}")
                        return {
                            "file": filename,
                            "status": "error",
                            "error": f"API error: {response.status}",
                            "details": error_text[:200]
                        }
                        
        except Exception as e:
            print(f"❌ Критическая ошибка: {e}")
            import traceback
            traceback.print_exc()
            
            return {
                "file": os.path.basename(file_path),
                "status": "error",
                "error": str(e)
            }

# ===================== ТЕСТ КЛЮЧА =====================
@app.get("/test-key")
async def test_key():
    """Тестирует DeepSeek API"""
    
    test_prompt = "Ответь одним словом: 'РАБОТАЕТ'"
    
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}" if DEEPSEEK_API_KEY else ""
    }
    
    payload = {
        "model": "deepseek-chat",
        "messages": [{"role": "user", "content": test_prompt}],
        "max_tokens": 10
    }
    
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                DEEPSEEK_URL, 
                json=payload, 
                headers=headers,
                timeout=10
            ) as response:
                
                if response.status == 200:
                    result = await response.json()
                    answer = result['choices'][0]['message']['content'].strip()
                    
                    return {
                        "status": "working",
                        "model": "deepseek-chat",
                        "response": answer,
                        "note": "DeepSeek API работает"
                    }
                elif response.status == 401:
                    return {
                        "status": "no_key",
                        "message": "API требует ключ. Получите на platform.deepseek.com (можно бесплатно)"
                    }
                else:
                    error_text = await response.text()
                    return {
                        "status": "error",
                        "error": f"HTTP {response.status}",
                        "details": error_text[:200]
                    }
                    
    except Exception as e:
        return {
            "status": "error",
            "error": str(e),
            "message": "Проверьте интернет-соединение"
        }

# ===================== ОСНОВНАЯ ЛОГИКА =====================
analyzer = DeepSeekAnalyzer(debug=True)  # Включен режим отладки

async def analyze_all_works():
    """Анализирует все работы в папке data"""
    all_results = {}
    
    # Находим все папки студентов
    student_folders = [f for f in os.listdir(DATA_FOLDER) 
                      if os.path.isdir(os.path.join(DATA_FOLDER, f))]
    
    print(f"\n{'═'*60}")
    print(f"👨‍🎓 Найдено студентов: {len(student_folders)}")
    print(f"{'═'*60}")
    
    # Ограничим для теста
    test_limit = 3
    if len(student_folders) > test_limit:
        print(f"⚠️  Тест: только {test_limit} студента")
        student_folders = student_folders[:test_limit]
    
    for student_id in student_folders:
        print(f"\n📂 ОБРАБОТКА СТУДЕНТА: {student_id}")
        student_path = os.path.join(DATA_FOLDER, student_id)
        student_results = []
        
        # Ищем поддерживаемые файлы
        files = []
        for ext in ['*.txt', '*.docx', '*.doc']:
            files.extend(glob.glob(os.path.join(student_path, ext)))
        
        if not files:
            print(f"   ⚠️  Нет поддерживаемых файлов (TXT/DOCX)")
            all_results[student_id] = [{
                "file": "нет файлов",
                "status": "info",
                "message": f"В папке студента {student_id} нет файлов TXT или DOCX"
            }]
            continue
        
        # Ограничим количество файлов для теста
        files = files[:2]
        
        print(f"   📄 Файлов для анализа: {len(files)}")
        
        # Анализируем каждый файл
        for i, file_path in enumerate(files):
            print(f"\n   {i+1}. АНАЛИЗ ФАЙЛА: {os.path.basename(file_path)}")
            print(f"   {'─'*50}")
            result = await analyzer.analyze_file(file_path)
            student_results.append(result)
            
            # Пауза между запросами
            if i < len(files) - 1:
                print(f"\n   ⏳ Пауза 1 секунда...")
                await asyncio.sleep(1)
        
        all_results[student_id] = student_results
        
        # Сохраняем результат
        result_file = os.path.join(RESULTS_FOLDER, f"{student_id}.json")
        with open(result_file, 'w', encoding='utf-8') as f:
            json.dump(student_results, f, ensure_ascii=False, indent=2)
        print(f"\n   💾 Результат сохранен: {result_file}")
    
    return all_results

# ===================== API ЭНДПОИНТЫ =====================
@app.get("/", response_class=HTMLResponse)
async def home():
    return """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Проверка работ через DeepSeek</title>
        <style>
            body { 
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                margin: 0;
                padding: 20px;
                background: linear-gradient(135deg, #0ea5e9 0%, #3b82f6 100%);
                min-height: 100vh;
            }
            .container { 
                max-width: 800px;
                margin: 0 auto;
                background: white;
                padding: 30px;
                border-radius: 15px;
                box-shadow: 0 20px 60px rgba(0,0,0,0.3);
            }
            h1 { 
                color: #333;
                text-align: center;
                margin-bottom: 10px;
            }
            .subtitle {
                text-align: center;
                color: #666;
                margin-bottom: 30px;
            }
            .info-box {
                background: #f0f9ff;
                padding: 15px;
                border-radius: 10px;
                margin: 20px 0;
                border-left: 4px solid #0ea5e9;
            }
            button { 
                display: block;
                width: 100%;
                padding: 18px;
                font-size: 18px;
                font-weight: bold;
                background: linear-gradient(135deg, #0ea5e9 0%, #3b82f6 100%);
                color: white;
                border: none;
                border-radius: 10px;
                cursor: pointer;
                transition: transform 0.2s, box-shadow 0.2s;
                margin: 20px 0;
            }
            button:hover { 
                transform: translateY(-2px);
                box-shadow: 0 10px 30px rgba(14, 165, 233, 0.4);
            }
            button:disabled { 
                background: #cccccc;
                cursor: not-allowed;
                transform: none;
                box-shadow: none;
            }
            .button-secondary {
                background: linear-gradient(135deg, #10b981 0%, #059669 100%);
                padding: 12px;
                font-size: 16px;
            }
            #result { 
                margin-top: 30px;
                padding: 25px;
                background: #f8fafc;
                border-radius: 10px;
                border-left: 5px solid #0ea5e9;
                max-height: 600px;
                overflow-y: auto;
            }
            .status-badge {
                display: inline-block;
                padding: 5px 12px;
                border-radius: 20px;
                font-size: 14px;
                margin-right: 10px;
                margin-bottom: 10px;
            }
            .status-success { background: #d1fae5; color: #065f46; }
            .status-error { background: #fee2e2; color: #991b1b; }
            .status-info { background: #dbeafe; color: #1e40af; }
            pre {
                background: #1e293b;
                color: #e2e8f0;
                padding: 15px;
                border-radius: 8px;
                overflow-x: auto;
                font-family: 'Courier New', monospace;
                font-size: 13px;
                line-height: 1.4;
                margin-top: 10px;
            }
            .file-info {
                background: #f1f5f9;
                padding: 10px;
                border-radius: 5px;
                margin: 10px 0;
                font-size: 14px;
                color: #475569;
            }
            .log-link {
                display: inline-block;
                margin-top: 10px;
                padding: 5px 10px;
                background: #e0f2fe;
                color: #0369a1;
                text-decoration: none;
                border-radius: 5px;
                font-size: 12px;
            }
            .log-link:hover {
                background: #bae6fd;
            }
        </style>
    </head>
    <body>
        <div class="container">
            <h1>📚 Проверка студенческих работ</h1>
            <p class="subtitle">Используется DeepSeek API для анализа файлов TXT и DOCX</p>
            
            <div class="info-box">
                <p><strong>📁 Папка с работами:</strong> <code>data/data_files/</code></p>
                <p><strong>💾 Результаты:</strong> <code>results/</code></p>
                <p><strong>📋 Логи текстов:</strong> <code>logs/</code></p>
                <p><strong>🤖 Модель:</strong> DeepSeek Chat</p>
                <p><strong>📄 Поддерживает:</strong> TXT, DOCX файлы</p>
                <p><strong>💰 Стоимость:</strong> Бесплатно</p>
                <p><strong>🔍 Режим отладки:</strong> ВКЛЮЧЕН</p>
            </div>
            
            <button onclick="testKey()" class="button-secondary">
                🔐 Тестировать DeepSeek API
            </button>
            
            <button onclick="checkWorks()" id="checkBtn">
                🚀 Начать проверку работ
            </button>
            
            <div id="loading" style="display: none; text-align: center; padding: 20px;">
                <div style="color: #0ea5e9; font-size: 18px;">
                    ⏳ Идет анализ работ через DeepSeek...
                </div>
                <div style="margin-top: 10px; color: #666;">
                    Смотрите текст в консоли и папке logs/
                </div>
            </div>
            
            <div id="result" style="display: none;">
                <h3>📊 Результаты анализа:</h3>
                <div id="output"></div>
            </div>
        </div>
        
        <script>
            async function testKey() {
                const resultDiv = document.getElementById('result');
                const output = document.getElementById('output');
                
                output.innerHTML = '<div style="text-align: center;">🔐 Тестирую DeepSeek API...</div>';
                resultDiv.style.display = 'block';
                
                try {
                    const response = await fetch('/test-key');
                    const data = await response.json();
                    
                    let html = '<div style="padding: 20px; background: #f8fafc; border-radius: 10px;">';
                    
                    if (data.status === 'working') {
                        html += `<div style="color: #10b981; font-size: 18px; margin-bottom: 15px;">
                            ✅ DeepSeek API РАБОТАЕТ!
                        </div>
                        <p><strong>Модель:</strong> ${data.model}</p>
                        <p><strong>Ответ:</strong> ${data.response}</p>
                        <p><strong>Примечание:</strong> ${data.note || ''}</p>`;
                    } else if (data.status === 'no_key') {
                        html += `<div style="color: #f59e0b; font-size: 18px;">
                            ⚠️ ${data.message}
                        </div>
                        <p style="margin-top: 15px;">
                            Получите бесплатный ключ на: 
                            <a href="https://platform.deepseek.com/api_keys" target="_blank">
                                platform.deepseek.com
                            </a>
                        </p>`;
                    } else {
                        html += `<div style="color: #ef4444; font-size: 18px;">
                            ❌ Ошибка: ${data.error || 'Неизвестная ошибка'}
                        </div>
                        <p style="margin-top: 10px;">${data.message || ''}</p>`;
                    }
                    
                    html += '</div>';
                    output.innerHTML = html;
                    
                } catch (error) {
                    output.innerHTML = `<div style="color: #ef4444; padding: 20px;">
                        ❌ Ошибка соединения: ${error.message}
                    </div>`;
                }
            }
            
            async function checkWorks() {
                const btn = document.getElementById('checkBtn');
                const loading = document.getElementById('loading');
                const result = document.getElementById('result');
                const output = document.getElementById('output');
                
                // Показываем загрузку
                btn.disabled = true;
                btn.textContent = '⏳ Анализ...';
                loading.style.display = 'block';
                result.style.display = 'none';
                output.innerHTML = '';
                
                try {
                    const response = await fetch('/check', {
                        method: 'POST',
                        headers: {
                            'Content-Type': 'application/json'
                        }
                    });
                    
                    const data = await response.json();
                    
                    // Форматируем вывод
                    let html = `<div style="margin-bottom: 20px;">
                        <h4>${data.message}</h4>
                        <p><strong>📁 Результаты:</strong> ${data.saved_to}</p>
                        <p><strong>📋 Логи текстов:</strong> logs/</p>
                    </div>`;
                    
                    // Для каждого студента
                    for (const [studentId, works] of Object.entries(data.results)) {
                        html += `<div style="margin-bottom: 25px; padding-bottom: 20px; border-bottom: 1px solid #e2e8f0;">
                            <h4>👨‍🎓 Студент ID: ${studentId}</h4>`;
                        
                        works.forEach(work => {
                            let statusClass = 'status-info';
                            if (work.status === 'success') statusClass = 'status-success';
                            if (work.status === 'error') statusClass = 'status-error';
                            
                            html += `<div style="margin-bottom: 15px; padding: 15px; background: white; border-radius: 8px; box-shadow: 0 2px 5px rgba(0,0,0,0.1);">
                                <span class="status-badge ${statusClass}">${work.status}</span>
                                <strong style="font-size: 16px;">${work.file}</strong>`;
                            
                            if (work.log_file) {
                                html += `<a href="#" onclick="event.preventDefault(); alert('Лог сохранен в: ${work.log_file}');" class="log-link">
                                    📋 Показать путь к логу
                                </a>`;
                            }
                            
                            if (work.content_preview) {
                                html += `<div class="file-info">
                                    <strong>Фрагмент текста:</strong> ${work.content_preview}
                                </div>`;
                            }
                            
                            if (work.status === 'success' && work.analysis) {
                                html += `<pre>${JSON.stringify(work.analysis, null, 2)}</pre>`;
                            } else if (work.error) {
                                html += `<div style="color: #dc2626; margin-top: 10px;">
                                    <strong>Ошибка:</strong> ${work.error}<br>
                                    ${work.details ? `<small>${work.details}</small>` : ''}
                                </div>`;
                            } else if (work.message) {
                                html += `<div style="color: #475569; margin-top: 10px;">
                                    ${work.message}
                                </div>`;
                            }
                            
                            html += `</div>`;
                        });
                        
                        html += `</div>`;
                    }
                    
                    output.innerHTML = html;
                    
                } catch (error) {
                    output.innerHTML = `<div style="color: #dc2626; padding: 20px; background: #fef2f2; border-radius: 10px;">
                        <strong>❌ Ошибка:</strong> ${error.message}
                    </div>`;
                } finally {
                    // Скрываем загрузку, показываем результаты
                    loading.style.display = 'none';
                    result.style.display = 'block';
                    btn.disabled = false;
                    btn.textContent = '🔄 Проверить снова';
                }
            }
        </script>
    </body>
    </html>
    """

@app.post("/check")
async def check_works():
    """Эндпоинт для запуска проверки"""
    try:
        print("\n" + "="*60)
        print("🚀 ЗАПУСК ПРОВЕРКИ ЧЕРЕЗ DEEPSEEK API")
        print("="*60)
        print(f"📁 Логи сохраняются в: {LOGS_FOLDER}/")
        print("="*60)
        
        results = await analyze_all_works()
        
        # Статистика
        total_students = len(results)
        total_files = sum(len(files) for files in results.values())
        success_files = sum(
            sum(1 for f in files if f.get('status') == 'success')
            for files in results.values()
        )
        
        print(f"\n{'='*60}")
        print("✅ ПРОВЕРКА ЗАВЕРШЕНА!")
        print(f"   👨‍🎓 Студентов: {total_students}")
        print(f"   📄 Файлов: {total_files}")
        print(f"   ✅ Успешно: {success_files}")
        print(f"   ❌ Ошибок: {total_files - success_files}")
        print(f"   📋 Логов создано: {len(os.listdir(LOGS_FOLDER)) if os.path.exists(LOGS_FOLDER) else 0}")
        print(f"{'='*60}")
        
        return {
            "status": "success",
            "message": f"✅ Проверено {success_files}/{total_files} работ у {total_students} студентов",
            "results": results,
            "saved_to": RESULTS_FOLDER,
            "logs_folder": LOGS_FOLDER,
            "statistics": {
                "total_students": total_students,
                "total_files": total_files,
                "success_files": success_files,
                "failed_files": total_files - success_files
            }
        }
        
    except Exception as e:
        print(f"❌ КРИТИЧЕСКАЯ ОШИБКА: {e}")
        import traceback
        traceback.print_exc()
        
        raise HTTPException(
            status_code=500,
            detail={
                "error": str(e),
                "traceback": traceback.format_exc()[:500]
            }
        )

if __name__ == "__main__":
    import uvicorn
    
    print("💡 Для работы с DOCX файлами требуется библиотека python-docx")
    print("   Установите: pip install python-docx")
    
    print("\n" + "="*60)
    print("🚀 СЕРВЕР ПРОВЕРКИ РАБОТ ЗАПУЩЕН")
    print("="*60)
    print(f"📁 Папка с данными: {DATA_FOLDER}")
    print(f"💾 Результаты: {RESULTS_FOLDER}")
    print(f"📋 Логи текстов: {LOGS_FOLDER}")
    print(f"🤖 Модель: DeepSeek Chat")
    print(f"📄 Поддерживает: TXT, DOCX файлы")
    print(f"🔑 Ключ: {'установлен' if DEEPSEEK_API_KEY else 'не требуется (может работать без ключа)'}")
    print(f"🔍 Режим отладки: ВКЛЮЧЕН")
    print("🌐 Откройте: http://localhost:8000")
    print("="*60)
    
    uvicorn.run(app, host="0.0.0.0", port=8000, reload=False)