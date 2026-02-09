import os
import json
import glob
import asyncio
import base64
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pathlib import Path
from typing import Dict, List
from openai import OpenAI
import tiktoken
from config import OPENAI_API_KEY, MODEL_NAME


app = FastAPI(title="Проверка работ студентов")

DATA_FOLDER = "data/data_files"
RESULTS_FOLDER = "results"
os.makedirs(RESULTS_FOLDER, exist_ok=True)

# ===================== OPENAI API =====================
# Получите ключ на https://platform.openai.com/api-keys

client = OpenAI(api_key=OPENAI_API_KEY)

print(f"✅ Используется модель: {MODEL_NAME}")
print(f"💰 Стоимость: ~$0.15/1M входных токенов")

class OpenAIAnalyzer:
    """Анализатор через OpenAI GPT-4o mini"""
    
    @staticmethod
    def estimate_tokens(text: str) -> int:
        """Примерная оценка токенов"""
        return len(text) // 4  # Простая оценка
    
    async def analyze_file(self, file_path: str) -> Dict:
        """Анализирует файл через OpenAI API"""
        try:
            filename = os.path.basename(file_path)
            print(f"🔍 Анализирую файл: {filename}")
            
            # Читаем файл
            with open(file_path, 'rb') as f:
                file_content = f.read()
            
            print(f"   📊 Размер файла: {len(file_content)} bytes")
            
            # Проверяем размер (лимит OpenAI ~20MB для файлов)
            max_size = 20 * 1024 * 1024
            if len(file_content) > max_size:
                return {
                    "file": filename,
                    "status": "error",
                    "error": f"Файл слишком большой ({len(file_content)//1024}KB > {max_size//1024}KB)"
                }
            
            # Определяем тип файла
            ext = Path(file_path).suffix.lower()
            mime_type = self._get_mime_type(ext)
            
            # Промпт для анализа
            prompt = """Ты - опытный преподаватель. Проанализируй студенческую работу.

Проверь работу по критериям:
1. Соответствие теме задания (0-10 баллов)
2. Полнота раскрытия темы (0-10)
3. Структура и логика изложения (0-10)
4. Грамотность и стиль (0-10)
5. Оформление (0-5)
6. Общая оценка и рекомендации

Верни ответ в ЧИСТОМ JSON формате (только JSON, без текста до или после):
{
  "file_name": "название файла",
  "criteria_scores": {
    "topic_compliance": число,
    "topic_completeness": число,
    "structure": число,
    "grammar": число,
    "formatting": число
  },
  "total_score": "X/45",
  "strengths": ["до 3 сильных сторон"],
  "weaknesses": ["до 3 слабых сторон"],
  "recommendations": ["2-3 конкретных рекомендации"],
  "summary": "краткое резюме на 2-3 предложения"
}"""
            
            try:
                # Отправка запроса в OpenAI
                response = client.chat.completions.create(
                    model=MODEL_NAME,
                    messages=[
                        {
                            "role": "system",
                            "content": "Ты - строгий, но справедливый преподаватель. Анализируй работы объективно."
                        },
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {
                                    "type": "file",
                                    "file": file_content,
                                    "filename": filename
                                }
                            ]
                        }
                    ],
                    temperature=0.3,
                    max_tokens=1000,
                    response_format={"type": "json_object"}
                )
                
                # Получаем ответ
                response_text = response.choices[0].message.content
                
                # Парсим JSON
                try:
                    analysis = json.loads(response_text)
                    
                    # Добавляем информацию о стоимости
                    input_tokens = response.usage.prompt_tokens
                    output_tokens = response.usage.completion_tokens
                    estimated_cost = (input_tokens * 0.15 / 1_000_000) + (output_tokens * 0.60 / 1_000_000)
                    
                    return {
                        "file": filename,
                        "status": "success",
                        "analysis": analysis,
                        "tokens": {
                            "input": input_tokens,
                            "output": output_tokens,
                            "total": response.usage.total_tokens,
                            "estimated_cost": f"${estimated_cost:.6f}"
                        }
                    }
                    
                except json.JSONDecodeError:
                    return {
                        "file": filename,
                        "status": "success",
                        "analysis": {"raw_response": response_text[:500]},
                        "note": "Не удалось распарсить JSON"
                    }
                    
            except Exception as e:
                return {
                    "file": filename,
                    "status": "error",
                    "error": f"OpenAI API error: {str(e)}"
                }
                
        except Exception as e:
            return {
                "file": os.path.basename(file_path),
                "status": "error",
                "error": f"Ошибка обработки файла: {str(e)}"
            }
    
    def _get_mime_type(self, ext: str) -> str:
        """Определяет MIME тип по расширению"""
        mime_map = {
            '.pdf': 'application/pdf',
            '.txt': 'text/plain',
            '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
            '.doc': 'application/msword',
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg'
        }
        return mime_map.get(ext, 'application/octet-stream')

# ===================== ТЕСТ КЛЮЧА =====================
@app.get("/test-key")
async def test_key():
    """Тестирует ключ OpenAI API"""
    
    if not OPENAI_API_KEY or OPENAI_API_KEY == "sk-...":
        return {
            "status": "not_set",
            "message": "Ключ не установлен. Получите на platform.openai.com"
        }
    
    try:
        # Простой тестовый запрос
        response = client.chat.completions.create(
            model=MODEL_NAME,
            messages=[
                {"role": "user", "content": "Ответь одним словом: 'РАБОТАЕТ'"}
            ],
            max_tokens=10
        )
        
        result = response.choices[0].message.content.strip()
        
        return {
            "status": "working",
            "model": MODEL_NAME,
            "response": result,
            "tokens_used": response.usage.total_tokens
        }
        
    except Exception as e:
        return {
            "status": "error",
            "error": str(e),
            "message": "Проверьте: 1) Ключ верный 2) Есть баланс 3) API доступно"
        }

# ===================== ОСНОВНАЯ ЛОГИКА =====================
analyzer = OpenAIAnalyzer()

async def analyze_all_works():
    """Анализирует все работы в папке data"""
    all_results = {}
    total_cost = 0
    
    # Находим все папки студентов
    student_folders = [f for f in os.listdir(DATA_FOLDER) 
                      if os.path.isdir(os.path.join(DATA_FOLDER, f))]
    
    print(f"👨‍🎓 Найдено студентов: {len(student_folders)}")
    
    # Ограничим для теста
    test_limit = 3  # Максимум студентов для теста
    if len(student_folders) > test_limit:
        print(f"⚠️  Ограничение теста: только {test_limit} студента(ов)")
        student_folders = student_folders[:test_limit]
    
    for student_id in student_folders:
        print(f"\n📂 Студент: {student_id}")
        student_path = os.path.join(DATA_FOLDER, student_id)
        student_results = []
        
        # Находим все файлы студента
        files = []
        for ext in ['*.pdf', '*.docx', '*.pptx', '*.txt']:
            files.extend(glob.glob(os.path.join(student_path, ext)))
        
        # Ограничим файлы для теста
        files = files[:2]  # Не более 2 файлов на студента
        
        print(f"   📄 Файлов для анализа: {len(files)}")
        
        # Анализируем каждый файл
        for i, file_path in enumerate(files):
            print(f"   {i+1}. Анализ: {os.path.basename(file_path)}")
            result = await analyzer.analyze_file(file_path)
            student_results.append(result)
            
            # Считаем стоимость
            if result.get('status') == 'success' and 'tokens' in result:
                cost = float(result['tokens']['estimated_cost'].replace('$', ''))
                total_cost += cost
                print(f"     💰 Стоимость: {result['tokens']['estimated_cost']}")
            
            # Пауза между запросами
            await asyncio.sleep(1)
        
        all_results[student_id] = student_results
        
        # Сохраняем результат
        result_file = os.path.join(RESULTS_FOLDER, f"{student_id}.json")
        with open(result_file, 'w', encoding='utf-8') as f:
            json.dump(student_results, f, ensure_ascii=False, indent=2)
        print(f"   💾 Результат сохранен")
    
    print(f"\n💰 Общая стоимость анализа: ${total_cost:.6f}")
    return all_results, total_cost

# ===================== API ЭНДПОИНТЫ =====================
@app.get("/", response_class=HTMLResponse)
async def home():
    return """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Проверка работ через GPT-4o mini</title>
        <style>
            body { 
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                margin: 0;
                padding: 20px;
                background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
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
                background: #f8f9fa;
                padding: 15px;
                border-radius: 10px;
                margin: 20px 0;
                border-left: 4px solid #10a37f;
            }
            button { 
                display: block;
                width: 100%;
                padding: 18px;
                font-size: 18px;
                font-weight: bold;
                background: linear-gradient(135deg, #10a37f 0%, #1a7f64 100%);
                color: white;
                border: none;
                border-radius: 10px;
                cursor: pointer;
                transition: transform 0.2s, box-shadow 0.2s;
                margin: 20px 0;
            }
            button:hover { 
                transform: translateY(-2px);
                box-shadow: 0 10px 30px rgba(16, 163, 127, 0.4);
            }
            button:disabled { 
                background: #cccccc;
                cursor: not-allowed;
                transform: none;
                box-shadow: none;
            }
            .button-secondary {
                background: linear-gradient(135deg, #4285F4 0%, #3367D6 100%);
                padding: 12px;
                font-size: 16px;
            }
            #result { 
                margin-top: 30px;
                padding: 25px;
                background: #f8f9fa;
                border-radius: 10px;
                border-left: 5px solid #10a37f;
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
            .status-success { background: #d4edda; color: #155724; }
            .status-error { background: #f8d7da; color: #721c24; }
            pre {
                background: #2d2d2d;
                color: #f8f8f2;
                padding: 15px;
                border-radius: 8px;
                overflow-x: auto;
                font-family: 'Courier New', monospace;
                font-size: 13px;
                line-height: 1.4;
            }
            .cost-info {
                background: #fff3cd;
                color: #856404;
                padding: 10px;
                border-radius: 5px;
                margin: 10px 0;
                text-align: center;
                font-weight: bold;
            }
        </style>
    </head>
    <body>
        <div class="container">
            <h1>📚 Проверка студенческих работ</h1>
            <p class="subtitle">Используется GPT-4o mini (OpenAI) для анализа файлов</p>
            
            <div class="info-box">
                <p><strong>📁 Папка с работами:</strong> <code>data/data_files/</code></p>
                <p><strong>💾 Результаты:</strong> <code>results/</code></p>
                <p><strong>🤖 Модель:</strong> GPT-4o mini</p>
                <p><strong>💰 Стоимость:</strong> ~$0.15/1M входных токенов</p>
            </div>
            
            <button onclick="testKey()" class="button-secondary">
                🔐 Тестировать ключ OpenAI
            </button>
            
            <button onclick="checkWorks()" id="checkBtn">
                🚀 Начать проверку работ
            </button>
            
            <div id="loading" style="display: none; text-align: center; padding: 20px;">
                <div style="color: #10a37f; font-size: 18px;">
                    ⏳ Идет анализ работ через GPT-4o...
                </div>
                <div style="margin-top: 10px; color: #666;">
                    Это может занять несколько минут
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
                
                output.innerHTML = '<div style="text-align: center;">🔐 Тестирую ключ OpenAI...</div>';
                resultDiv.style.display = 'block';
                
                try {
                    const response = await fetch('/test-key');
                    const data = await response.json();
                    
                    let html = '<div style="padding: 20px; background: #f8f9fa; border-radius: 10px;">';
                    
                    if (data.status === 'working') {
                        html += `<div style="color: green; font-size: 18px; margin-bottom: 15px;">
                            ✅ Ключ РАБОТАЕТ!
                        </div>
                        <p><strong>Модель:</strong> ${data.model}</p>
                        <p><strong>Ответ:</strong> ${data.response}</p>
                        <p><strong>Токенов использовано:</strong> ${data.tokens_used}</p>`;
                    } else if (data.status === 'not_set') {
                        html += `<div style="color: orange; font-size: 18px;">
                            ⚠️ ${data.message}
                        </div>
                        <p style="margin-top: 15px;">
                            Получите ключ на: 
                            <a href="https://platform.openai.com/api-keys" target="_blank">
                                platform.openai.com/api-keys
                            </a>
                        </p>`;
                    } else {
                        html += `<div style="color: red; font-size: 18px;">
                            ❌ Ошибка: ${data.error || 'Неизвестная ошибка'}
                        </div>
                        <p style="margin-top: 10px;">${data.message || ''}</p>`;
                    }
                    
                    html += '</div>';
                    output.innerHTML = html;
                    
                } catch (error) {
                    output.innerHTML = `<div style="color: red; padding: 20px;">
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
                    let html = '';
                    
                    if (data.total_cost) {
                        html += `<div class="cost-info">
                            💰 Ориентировочная стоимость анализа: $${data.total_cost}
                        </div>`;
                    }
                    
                    html += `<div style="margin-bottom: 20px;">
                        <h4>${data.message}</h4>
                        <p><strong>📁 Сохранено в:</strong> ${data.saved_to}</p>
                    </div>`;
                    
                    // Для каждого студента
                    for (const [studentId, works] of Object.entries(data.results)) {
                        html += `<div style="margin-bottom: 25px; padding-bottom: 20px; border-bottom: 1px solid #ddd;">
                            <h4>👨‍🎓 Студент ID: ${studentId}</h4>`;
                        
                        works.forEach(work => {
                            const statusClass = work.status === 'success' ? 'status-success' : 'status-error';
                            html += `<div style="margin-bottom: 15px; padding: 15px; background: white; border-radius: 8px; box-shadow: 0 2px 5px rgba(0,0,0,0.1);">
                                <span class="status-badge ${statusClass}">${work.status}</span>
                                <strong style="font-size: 16px;">${work.file}</strong>`;
                            
                            if (work.status === 'success') {
                                if (work.analysis) {
                                    html += `<pre style="margin-top: 10px;">${JSON.stringify(work.analysis, null, 2)}</pre>`;
                                }
                                if (work.tokens) {
                                    html += `<div style="margin-top: 10px; color: #666; font-size: 14px;">
                                        Токены: входные ${work.tokens.input}, выходные ${work.tokens.output} 
                                        | Стоимость: ${work.tokens.estimated_cost}
                                    </div>`;
                                }
                            } else {
                                html += `<div style="color: #dc3545; margin-top: 10px;">
                                    <strong>Ошибка:</strong> ${work.error}<br>
                                    ${work.details ? `<small>${work.details}</small>` : ''}
                                </div>`;
                            }
                            
                            html += `</div>`;
                        });
                        
                        html += `</div>`;
                    }
                    
                    output.innerHTML = html;
                    
                } catch (error) {
                    output.innerHTML = `<div style="color: #dc3545; padding: 20px; background: #f8f9fa; border-radius: 10px;">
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
        print("\n" + "="*50)
        print("🚀 ЗАПУСК ПРОВЕРКИ ЧЕРЕЗ GPT-4o mini")
        print("="*50)
        
        results, total_cost = await analyze_all_works()
        
        # Статистика
        total_students = len(results)
        total_files = sum(len(files) for files in results.values())
        success_files = sum(
            sum(1 for f in files if f.get('status') == 'success')
            for files in results.values()
        )
        
        print(f"\n✅ ПРОВЕРКА ЗАВЕРШЕНА!")
        print(f"   Студентов: {total_students}")
        print(f"   Файлов: {total_files}")
        print(f"   Успешно: {success_files}")
        print(f"   💰 Ориентировочная стоимость: ${total_cost:.6f}")
        print("="*50)
        
        return {
            "status": "success",
            "message": f"✅ Проверено {success_files}/{total_files} работ у {total_students} студентов",
            "results": results,
            "total_cost": f"${total_cost:.6f}",
            "saved_to": RESULTS_FOLDER,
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
    
    print("="*60)
    print("🚀 СЕРВЕР ПРОВЕРКИ РАБОТ ЗАПУЩЕН")
    print("="*60)
    print(f"📁 Папка с данными: {DATA_FOLDER}")
    print(f"💾 Результаты: {RESULTS_FOLDER}")
    print(f"🤖 Модель: {MODEL_NAME}")
    print("🌐 Откройте: http://localhost:8000")
    print("="*60)
    
    uvicorn.run(app, host="0.0.0.0", port=8000, reload=False)