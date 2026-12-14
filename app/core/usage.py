"""Conservative display-only estimate; never a billing or quota figure."""
def rough_token_estimate(text: str) -> int:
    return max(1,(len(text)+3)//4) if text else 0
