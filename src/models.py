from pydantic import BaseModel, Field
from typing import List, Optional

class Stock(BaseModel):
    symbol: str
    exchange: str = "NSE"
    quantity: int
    average_price: float
    current_price: Optional[float] = None
    profit_loss_percent: Optional[float] = None

    @property
    def current_value(self) -> Optional[float]:
        if self.current_price is not None:
            return self.current_price * self.quantity
        return None

    @property
    def investment_value(self) -> float:
        return self.average_price * self.quantity

class Portfolio(BaseModel):
    stocks: List[Stock] = Field(default_factory=list)

    def calculate_metrics(self):
        """
        Updates profit_loss_percent for all stocks if current_price is available.
        Shares that cost nothing (e.g. bonus shares) have no meaningful gain, so they stay None.
        """
        for stock in self.stocks:
            if stock.current_price is not None and stock.average_price:
                stock.profit_loss_percent = ((stock.current_price - stock.average_price) / stock.average_price) * 100
