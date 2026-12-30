from app.detector.person import person_recognizer
from app.detector.stub import decide_fragments

examples = [
    # allow
    [
        {"id": "f1", "text": "Подготовь структуру отчёта за месяц"}
    ],
    # mask
    [
        {"id": "f1", "text": "Отправь письмо на user@example.com"},
        {"id": "f2", "text": "И копию на admin@test.org"}
    ],
    # block
    [
        {"id": "f1", "text": "Заключи договор с ООО Рогатые Копыта"}
    ],
]

person_recognizer.load()
for i, fragments in enumerate(examples, 1):
    result = decide_fragments(fragments)
    print("=" * 60)
    print(f"Пример {i}")
    print("Вердикт:", result["verdict"])
    print("incident:", result["incident"])
    print()
