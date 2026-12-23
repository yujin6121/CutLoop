"""레이아웃 반응형 보정 유틸 (Layout Utils).

Qt의 QComboBox는 기본적으로 "가장 긴 항목 텍스트"를 기준으로 최소 폭을
잡아서, 항목이 길면 창을 줄일 때 설정 패널 내용이 잘리게 된다.
이 모듈은 콤보박스가 최소 폭을 강제하지 않도록(필요 시 텍스트를 말줄임)
일괄 조정한다.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QSizePolicy, QWidget

# 콤보박스가 보장할 최소 글자 수 (이보다 좁아지면 텍스트는 말줄임)
_MIN_CONTENTS_LENGTH = 8


def make_combos_responsive(root: QWidget) -> None:
    """root 하위의 모든 QComboBox가 창 최소 폭을 강제하지 않도록 조정하고,
    부모 레이아웃에 여유 공간이 있으면 가로로 자연스럽게 확장되게 한다.
    macOS에서 팝업 컨테이너의 흰색 배경이 비치지 않도록 투명 속성도 함께 적용한다.
    """
    for combo in root.findChildren(QComboBox):
        combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        if combo.minimumContentsLength() < _MIN_CONTENTS_LENGTH:
            combo.setMinimumContentsLength(_MIN_CONTENTS_LENGTH)
        combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        view = combo.view()
        container = view.parentWidget() if view is not None else None
        if container is not None:
            container.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            container.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
            container.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)


def make_responsive(root: QWidget) -> None:
    """화면/다이얼로그 전체의 반응형 보정을 적용한다."""
    make_combos_responsive(root)
