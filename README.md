# SmartThings AC AI Comfort

Home Assistant 커스텀 통합. 공식 SmartThings 통합이 이미 붙어 있는 삼성·SmartThings 기기에, AI Comfort와 애드온 기능을 같은 기기로 붙인다.

실행 중인 집 설정은 이 저장소와 별도로 `Docker/HA/config/custom_components/smartthings_ac_ai`를 쓴다. 이쪽이 그 코드의 독립 사본이다.

## 하는 일

- 삼성 에어컨 AI Comfort(`aIComfort`)를 climate `auto` 모드로 넣는다.
- `wind_free_sleep` 프리셋 표시를 `무풍 취침`으로 바꾼다. 공식 한국어 번역은 무풍과 무풍 취침을 둘 다 `무풍`으로 적기 때문이다. 명령은 다시 `windFreeSleep`으로 보낸다.
- `Capability.MODE`만 있는 팬(티오람XS 등)을 `preset_mode`로 제어한다.
- 옵션 모드, 필터, 정수기, 냉온수매트 좌·우, 현관문, 세탁건조기 같은 커스텀 capability를 센서·스위치·셀렉트 등으로 만들고, 공식 SmartThings config entry의 같은 기기에 붙인다.

전제: 공식 `smartthings` 통합이 설정되어 있고 기기가 올라와 있어야 한다.

## 설치

`custom_components/smartthings_ac_ai`를 Home Assistant 설정 디렉터리의 `custom_components/` 아래에 넣는다.

`configuration.yaml`:

```yaml
smartthings_ac_ai: {}
```

Home Assistant를 재시작한다.

## 이 집 전용 값

`__init__.py`의 `_HOMEKIT_HIDE_FAN_BUTTON`은 안방 에어컨 `climate.byeoggeolihyeong_eeokeon`에 HomeKit 팬 스위치가 붙지 않게 하는 예외다. 다른 집에서는 비우면 된다.
