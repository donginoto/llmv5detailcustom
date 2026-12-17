## About

This project is a personal customized fork of [llm-translator](https://github.com/1234anon/llm-translator).  
It includes modifications for extended functionality and personal preferences.  
All credits to the original author, 1234anon.

## 번역문 관리

메시지의 더보기 메뉴에서 클립보드 모양의 **번역문 관리**를 누르면 세 가지 작업을 선택할 수 있습니다.

- **번역문 전체 복사**는 현재 메시지에서 선택한 스와이프의 번역문만 복사합니다. 원문을 보고 있어도 복사할 수 있습니다. 번역문에 포함된 줄바꿈과 마크다운은 유지되며 확장이 화면에 추가한 원문과 접기 태그는 제외됩니다.
- **기존 번역 불러오기**는 마지막으로 저장한 번역을 현재 표시 설정에 맞춰 다시 보여 줍니다.
- **외부 번역문 등록**은 직접 붙여 넣은 번역을 원문과 별도로 저장합니다. 기존 번역이 있으면 **덮어쓰기**로 교체할 수 있습니다. 같은 원문의 브라우저 번역 캐시도 갱신됩니다.

**빠른 복사**는 Shift 키를 누른 채 클립보드 아이콘을 클릭하면 됩니다. 저장된 번역이 없으면 복사와 불러오기는 비활성화됩니다.

세 작업 모두 번역 API를 호출하지 않습니다. 새 메시지의 자동 번역은 별도 설정입니다.
