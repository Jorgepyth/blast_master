//+------------------------------------------------------------------+
//| Trade.mqh - la colocacion de las dos mitades y su proteccion      |
//| (spec 003, T63 y T64; RF-29, RF-30, RF-33; plan 2.4, 2.5, 3.7).    |
//|                                                                   |
//| Cada mitad es una posicion a mercado con su numero magico y con   |
//| el stop y el objetivo adjuntos (A: tp_a, B: tp_b). Despues de     |
//| enviar las dos quedan los eventos: placed si se lleno alguna y,   |
//| por mitad, filled (precio, volumen y comision de la transaccion,  |
//| y el stop y el objetivo que tiene la posicion en el servidor) o   |
//| rejected con el codigo del broker.                                |
//|                                                                   |
//| Cada segundo BmGuardProtection revisa las posiciones propias. A   |
//| una sin stop o sin objetivo le pone los de su orden               |
//| (processing\<plan>.txt); si a los protection_timeout_s de abierta |
//| sigue sin ellos, la cierra a mercado y queda protection_failed.   |
//| Sin su orden legible no hay con que completarla: se cierra ya.    |
//|                                                                   |
//| Cada segundo BmManageHalfB lleva el stop de la mitad B a la       |
//| entrada cuando la mitad A se cierra por su objetivo, o cierra B   |
//| si el precio ya paso la entrada (T64; RF-30, plan 3.7).           |
//|                                                                   |
//| En la cuenta demo la colocacion y el cierre estan apagados hasta  |
//| T76 (BM_DEMO_PLACEMENT_ENABLED): por ahora opera solo en el       |
//| probador. T66 agrega el resto de los eventos (deslizamiento,      |
//| llenado parcial, cierres por stop y objetivo).                    |
//+------------------------------------------------------------------+
#ifndef BLASTMASTER_TRADE_MQH
#define BLASTMASTER_TRADE_MQH

#include "Channel.mqh"
#include "Magic.mqh"
#include "Status.mqh"
#include "Requests.mqh"
#include "Events.mqh"
#include "Checks.mqh"

const bool   BM_DEMO_PLACEMENT_ENABLED = false;   // T76 la enciende: antes, ninguna tarea coloca en la demo
const string BM_PROCESSING_DIR         = "processing";

ulong g_bm_guard_problem_ms = 0;                  // cuando se aviso el ultimo cierre que no se pudo hacer

//+------------------------------------------------------------------+
//| Si este programa coloca y cierra: siempre en el probador; en la   |
//| demo, desde T76.                                                  |
//+------------------------------------------------------------------+
bool BmTradingAllowed(const bool tester)
  {
   return(tester || BM_DEMO_PLACEMENT_ENABLED);
  }

//+------------------------------------------------------------------+
//| El nombre del codigo de respuesta del broker, para el evento.     |
//+------------------------------------------------------------------+
string BmRetcodeName(const uint code)
  {
   switch(code)
     {
      case TRADE_RETCODE_REQUOTE:
         return("TRADE_RETCODE_REQUOTE");
      case TRADE_RETCODE_REJECT:
         return("TRADE_RETCODE_REJECT");
      case TRADE_RETCODE_CANCEL:
         return("TRADE_RETCODE_CANCEL");
      case TRADE_RETCODE_ERROR:
         return("TRADE_RETCODE_ERROR");
      case TRADE_RETCODE_TIMEOUT:
         return("TRADE_RETCODE_TIMEOUT");
      case TRADE_RETCODE_INVALID:
         return("TRADE_RETCODE_INVALID");
      case TRADE_RETCODE_INVALID_VOLUME:
         return("TRADE_RETCODE_INVALID_VOLUME");
      case TRADE_RETCODE_INVALID_PRICE:
         return("TRADE_RETCODE_INVALID_PRICE");
      case TRADE_RETCODE_INVALID_STOPS:
         return("TRADE_RETCODE_INVALID_STOPS");
      case TRADE_RETCODE_TRADE_DISABLED:
         return("TRADE_RETCODE_TRADE_DISABLED");
      case TRADE_RETCODE_MARKET_CLOSED:
         return("TRADE_RETCODE_MARKET_CLOSED");
      case TRADE_RETCODE_NO_MONEY:
         return("TRADE_RETCODE_NO_MONEY");
      case TRADE_RETCODE_PRICE_CHANGED:
         return("TRADE_RETCODE_PRICE_CHANGED");
      case TRADE_RETCODE_PRICE_OFF:
         return("TRADE_RETCODE_PRICE_OFF");
      case TRADE_RETCODE_TOO_MANY_REQUESTS:
         return("TRADE_RETCODE_TOO_MANY_REQUESTS");
      case TRADE_RETCODE_CLIENT_DISABLES_AT:
         return("TRADE_RETCODE_CLIENT_DISABLES_AT");
      case TRADE_RETCODE_INVALID_FILL:
         return("TRADE_RETCODE_INVALID_FILL");
      case TRADE_RETCODE_CONNECTION:
         return("TRADE_RETCODE_CONNECTION");
      case TRADE_RETCODE_LIMIT_POSITIONS:
         return("TRADE_RETCODE_LIMIT_POSITIONS");
     }
   return("TRADE_RETCODE_" + IntegerToString(code));
  }

//+------------------------------------------------------------------+
//| El llenado que admite el activo: el que deja un llenado parcial   |
//| si existe (RF-32).                                                |
//+------------------------------------------------------------------+
ENUM_ORDER_TYPE_FILLING BmFilling(const string symbol)
  {
   long modes = SymbolInfoInteger(symbol, SYMBOL_FILLING_MODE);
   if((modes & SYMBOL_FILLING_IOC) != 0)
      return(ORDER_FILLING_IOC);
   if((modes & SYMBOL_FILLING_FOK) != 0)
      return(ORDER_FILLING_FOK);
   return(ORDER_FILLING_RETURN);
  }

//+------------------------------------------------------------------+
//| Un precio redondeado al tick del activo.                          |
//+------------------------------------------------------------------+
double BmToTick(const string symbol, const double price)
  {
   double tick = SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_SIZE);
   int digits = (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS);
   if(tick > 0)
      return(NormalizeDouble(MathRound(price / tick) * tick, digits));
   return(NormalizeDouble(price, digits));
  }

//+------------------------------------------------------------------+
string BmPrice(const string symbol, const double price)
  {
   return(DoubleToString(price, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)));
  }

//+------------------------------------------------------------------+
string BmHalfName(const int half_code)
  {
   return(half_code == BM_HALF_A ? "A" : "B");
  }

//+------------------------------------------------------------------+
//| Selecciona una transaccion recien hecha. En la cuenta real puede  |
//| tardar un momento en aparecer en el historial: hasta 1 s.         |
//+------------------------------------------------------------------+
bool BmSelectDeal(const ulong deal)
  {
   if(deal == 0)
      return(false);
   bool tester = (bool)MQLInfoInteger(MQL_TESTER);
   for(int i = 0; i < 20; i++)
     {
      if(HistoryDealSelect(deal))
         return(true);
      if(tester)
         return(false);
      Sleep(50);
     }
   return(false);
  }

//+------------------------------------------------------------------+
//| Abre una mitad a mercado. true si quedo una posicion.             |
//+------------------------------------------------------------------+
bool BmOpenHalf(const BmOrder &order, const int half_code, const bool attach, MqlTradeResult &result)
  {
   MqlTradeRequest request;
   ZeroMemory(request);
   ZeroMemory(result);
   MqlTick tick;
   SymbolInfoTick(order.symbol, tick);
   bool buy = order.side == "buy";
   request.action = TRADE_ACTION_DEAL;
   request.symbol = order.symbol;
   request.volume = order.volume_half;
   request.type = buy ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   request.price = buy ? tick.ask : tick.bid;
   if(attach)
     {
      request.sl = BmToTick(order.symbol, order.stop);
      request.tp = BmToTick(order.symbol, half_code == BM_HALF_A ? order.tp_a : order.tp_b);
     }
   request.type_filling = BmFilling(order.symbol);
   request.magic = BmMagicFor(order.plan_number, half_code);
   request.comment = StringFormat("bm %I64d %s", order.plan_number, BmHalfName(half_code));
   bool sent = OrderSend(request, result);
   return(sent && (result.retcode == TRADE_RETCODE_DONE || result.retcode == TRADE_RETCODE_DONE_PARTIAL));
  }

//+------------------------------------------------------------------+
//| Coloca las dos mitades de una orden ya marcada procesada y deja   |
//| sus eventos. attach = false solo en la prueba de T63 del          |
//| probador (InpTesterNoProtection): las mitades salen sin stop ni   |
//| objetivo.                                                         |
//+------------------------------------------------------------------+
void BmPlace(const string dir, const BmOrder &order, const bool attach)
  {
   bool   filled[2];
   uint   code[2];
   string note[2];
   ulong  deal[2];
   for(int h = 0; h < 2; h++)
     {
      MqlTradeResult result;
      ResetLastError();
      filled[h] = BmOpenHalf(order, h == 0 ? BM_HALF_A : BM_HALF_B, attach, result);
      code[h] = result.retcode;
      deal[h] = result.deal;
      note[h] = BmPrintable(result.comment);
      if(!filled[h] && result.retcode == 0)
         note[h] = StringFormat("not sent (error %d)", GetLastError());
     }
   if(filled[0] || filled[1])
     {
      BmFields none;
      BmFieldsReset(none);
      BmEmit(dir, "placed", order.plan_number, "", none);
     }
   for(int h = 0; h < 2; h++)
     {
      int half_code = h == 0 ? BM_HALF_A : BM_HALF_B;
      string half = BmHalfName(half_code);
      BmFields extra;
      BmFieldsReset(extra);
      if(!filled[h])
        {
         BmAdd(extra, "reason", BmRetcodeName(code[h]));
         if(note[h] != "")
            BmAdd(extra, "detail", note[h]);
         BmEmit(dir, "rejected", order.plan_number, half, extra);
         PrintFormat("BlastMasterExecutor: plan %I64d half %s rejected: %s (%s)", order.plan_number, half,
                     BmRetcodeName(code[h]), note[h]);
         continue;
        }
      ulong position = 0;
      if(BmSelectDeal(deal[h]))
        {
         position = (ulong)HistoryDealGetInteger(deal[h], DEAL_POSITION_ID);
         BmAdd(extra, "ticket", IntegerToString((long)position));
         BmAdd(extra, "deal", IntegerToString((long)deal[h]));
         BmAdd(extra, "price", BmPrice(order.symbol, HistoryDealGetDouble(deal[h], DEAL_PRICE)));
         BmAdd(extra, "volume", BmNum(HistoryDealGetDouble(deal[h], DEAL_VOLUME), 8));
         BmAdd(extra, "commission", DoubleToString(HistoryDealGetDouble(deal[h], DEAL_COMMISSION), 2));
        }
      else
         BmAdd(extra, "deal", IntegerToString((long)deal[h]) + " not in the history yet");
      if(position != 0 && PositionSelectByTicket(position))
        {
         BmAdd(extra, "sl", BmPrice(order.symbol, PositionGetDouble(POSITION_SL)));
         BmAdd(extra, "tp", BmPrice(order.symbol, PositionGetDouble(POSITION_TP)));
        }
      BmAdd(extra, "deal_reason", "expert");
      BmEmit(dir, "filled", order.plan_number, half, extra);
      PrintFormat("BlastMasterExecutor: plan %I64d half %s filled: %s %s at %s, stop %s, target %s",
                  order.plan_number, half, order.side, BmGet(extra, "volume"), BmGet(extra, "price"),
                  BmGet(extra, "sl"), BmGet(extra, "tp"));
     }
  }

//+------------------------------------------------------------------+
//| La orden de un plan ya procesado; false si no esta o no se lee.   |
//+------------------------------------------------------------------+
bool BmReadProcessed(const string dir, const long plan, BmOrder &order)
  {
   BmFields fields;
   string problem, detail;
   if(!BmReadMessage(dir + "\\" + BM_PROCESSING_DIR, IntegerToString(plan) + ".txt", fields, problem))
      return(false);
   return(BmParseOrder(fields, order, detail) && order.plan_number == plan);
  }

//+------------------------------------------------------------------+
//| Le pone stop y objetivo a una posicion abierta.                   |
//+------------------------------------------------------------------+
bool BmSetProtection(const ulong ticket, const string symbol, const long magic, const double sl, const double tp,
                     MqlTradeResult &result)
  {
   MqlTradeRequest request;
   ZeroMemory(request);
   ZeroMemory(result);
   request.action = TRADE_ACTION_SLTP;
   request.position = ticket;
   request.symbol = symbol;
   request.sl = sl;
   request.tp = tp;
   request.magic = magic;
   return(OrderSend(request, result) && result.retcode == TRADE_RETCODE_DONE);
  }

//+------------------------------------------------------------------+
//| Cierra a mercado una posicion propia (ya seleccionada).           |
//+------------------------------------------------------------------+
bool BmClosePosition(const ulong ticket, MqlTradeResult &result)
  {
   string symbol = PositionGetString(POSITION_SYMBOL);
   bool buy = PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY;
   MqlTick tick;
   SymbolInfoTick(symbol, tick);
   MqlTradeRequest request;
   ZeroMemory(request);
   ZeroMemory(result);
   request.action = TRADE_ACTION_DEAL;
   request.position = ticket;
   request.symbol = symbol;
   request.volume = PositionGetDouble(POSITION_VOLUME);
   request.type = buy ? ORDER_TYPE_SELL : ORDER_TYPE_BUY;
   request.price = buy ? tick.bid : tick.ask;
   request.type_filling = BmFilling(symbol);
   request.magic = PositionGetInteger(POSITION_MAGIC);
   request.comment = "bm protection_failed";
   return(OrderSend(request, result) &&
          (result.retcode == TRADE_RETCODE_DONE || result.retcode == TRADE_RETCODE_DONE_PARTIAL));
  }

//+------------------------------------------------------------------+
//| Cierra a mercado una posicion propia (ya seleccionada) y deja el  |
//| evento kind de su mitad, con su resultado. Si no se puede cerrar  |
//| (por ejemplo, mercado cerrado), avisa a lo sumo una vez por       |
//| minuto: quien la llama lo reintenta en la vuelta siguiente.       |
//+------------------------------------------------------------------+
bool BmCloseWithEvent(const string dir, const ulong ticket, const long plan, const int half_code,
                      const string kind, const string detail)
  {
   string symbol = PositionGetString(POSITION_SYMBOL);
   MqlTradeResult closed;
   if(!BmClosePosition(ticket, closed))
     {
      ulong now = GetTickCount64();
      if(g_bm_guard_problem_ms == 0 || now - g_bm_guard_problem_ms >= 60000)
        {
         g_bm_guard_problem_ms = now;
         PrintFormat("BlastMasterExecutor: plan %I64d half %s (%s: %s) could not be closed: %s (%s)", plan,
                     BmHalfName(half_code), kind, detail, BmRetcodeName(closed.retcode),
                     BmPrintable(closed.comment));
        }
      return(false);
     }
   BmFields extra;
   BmFieldsReset(extra);
   BmAdd(extra, "ticket", IntegerToString((long)ticket));
   if(BmSelectDeal(closed.deal))
     {
      BmAdd(extra, "deal", IntegerToString((long)closed.deal));
      BmAdd(extra, "price", BmPrice(symbol, HistoryDealGetDouble(closed.deal, DEAL_PRICE)));
      BmAdd(extra, "volume", BmNum(HistoryDealGetDouble(closed.deal, DEAL_VOLUME), 8));
      BmAdd(extra, "profit", DoubleToString(HistoryDealGetDouble(closed.deal, DEAL_PROFIT), 2));
      BmAdd(extra, "commission", DoubleToString(HistoryDealGetDouble(closed.deal, DEAL_COMMISSION), 2));
      BmAdd(extra, "swap", DoubleToString(HistoryDealGetDouble(closed.deal, DEAL_SWAP), 2));
     }
   else
      BmAdd(extra, "deal", IntegerToString((long)closed.deal) + " not in the history yet");
   BmAdd(extra, "deal_reason", "expert");
   BmAdd(extra, "detail", detail);
   BmEmit(dir, kind, plan, BmHalfName(half_code), extra);
   PrintFormat("BlastMasterExecutor: plan %I64d half %s closed at %s: %s (%s)", plan, BmHalfName(half_code),
               BmGet(extra, "price"), kind, detail);
   return(true);
  }

//+------------------------------------------------------------------+
//| Cada segundo: las posiciones propias sin stop o sin objetivo      |
//| (RF-29). skip_repair = true solo en la prueba de T63 del          |
//| probador: no les pone stop ni objetivo, como si el broker los     |
//| rechazara.                                                        |
//+------------------------------------------------------------------+
void BmGuardProtection(const string dir, const bool skip_repair)
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      long magic = PositionGetInteger(POSITION_MAGIC);
      long plan;
      int half_code;
      if(!BmDecodeMagic(magic, plan, half_code))
         continue;
      double sl = PositionGetDouble(POSITION_SL), tp = PositionGetDouble(POSITION_TP);
      if(sl != 0 && tp != 0)
         continue;
      string symbol = PositionGetString(POSITION_SYMBOL);
      long age = (long)(TimeTradeServer() - (datetime)PositionGetInteger(POSITION_TIME));
      BmOrder order;
      bool known = BmReadProcessed(dir, plan, order);
      if(known && age < order.protection_timeout_s)
        {
         if(skip_repair)
            continue;
         double want_sl = sl != 0 ? sl : BmToTick(symbol, order.stop);
         double want_tp = tp != 0 ? tp : BmToTick(symbol, half_code == BM_HALF_A ? order.tp_a : order.tp_b);
         MqlTradeResult set;
         if(BmSetProtection(ticket, symbol, magic, want_sl, want_tp, set))
            PrintFormat("BlastMasterExecutor: plan %I64d half %s: stop %s and target %s set after %I64d s", plan,
                        BmHalfName(half_code), BmPrice(symbol, want_sl), BmPrice(symbol, want_tp), age);
         else
            PrintFormat("BlastMasterExecutor: plan %I64d half %s: stop and target not set: %s (%s)", plan,
                        BmHalfName(half_code), BmRetcodeName(set.retcode), BmPrintable(set.comment));
         continue;
        }
      string missing = sl == 0 && tp == 0 ? "stop and target" : (sl == 0 ? "stop" : "target");
      string detail = known ? StringFormat("no %s after %I64d s", missing, age)
                      : StringFormat("no %s and its order is not readable", missing);
      BmCloseWithEvent(dir, ticket, plan, half_code, "protection_failed", detail);
     }
  }

//+------------------------------------------------------------------+
//| La hora en que la mitad A del plan se cerro por su objetivo;      |
//| false si sigue abierta o se cerro de otro modo. La busca por la   |
//| posicion de su transaccion de entrada, desde since.               |
//+------------------------------------------------------------------+
bool BmHalfAClosedAtTarget(const long plan, const datetime since, datetime &closed_at)
  {
   long magic_a = BmMagicFor(plan, BM_HALF_A);
   if(!HistorySelect(since, TimeTradeServer() + 86400))
      return(false);
   long position = -1;
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong deal = HistoryDealGetTicket(i);
      if(deal != 0 && HistoryDealGetInteger(deal, DEAL_MAGIC) == magic_a &&
         HistoryDealGetInteger(deal, DEAL_ENTRY) == DEAL_ENTRY_IN)
         position = HistoryDealGetInteger(deal, DEAL_POSITION_ID);
     }
   if(position < 0)
      return(false);
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong deal = HistoryDealGetTicket(i);
      if(deal == 0 || HistoryDealGetInteger(deal, DEAL_POSITION_ID) != position ||
         HistoryDealGetInteger(deal, DEAL_ENTRY) != DEAL_ENTRY_OUT)
         continue;
      if(HistoryDealGetInteger(deal, DEAL_REASON) != DEAL_REASON_TP)
         return(false);
      closed_at = (datetime)HistoryDealGetInteger(deal, DEAL_TIME);
      return(true);
     }
   return(false);
  }

//+------------------------------------------------------------------+
//| Cada segundo: la mitad B de un plan cuya mitad A se cerro por su  |
//| objetivo (RF-30, plan 3.7). Si el stop ya esta en la entrada o    |
//| mejor, no hace nada. Si el precio de salida de B (el de venta en  |
//| una compra) esta del lado bueno de la entrada, mueve el stop a la |
//| entrada (sl_to_entry); si no, cierra B a mercado                  |
//| (breakeven_missed). Si el broker rechaza el stop, lo reintenta en |
//| la vuelta siguiente y cierra solo si el precio cruza la entrada.  |
//| delay_s > 0 solo en la prueba de T64 del probador: espera esos    |
//| segundos desde el cierre de A, como un programa que tarda.        |
//+------------------------------------------------------------------+
void BmManageHalfB(const string dir, const int delay_s)
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      long plan;
      int half_code;
      if(!BmDecodeMagic(PositionGetInteger(POSITION_MAGIC), plan, half_code) || half_code != BM_HALF_B)
         continue;
      datetime opened = (datetime)PositionGetInteger(POSITION_TIME);
      datetime a_closed;
      if(!BmHalfAClosedAtTarget(plan, opened - 3600, a_closed))
         continue;
      if(TimeTradeServer() < a_closed + delay_s || !PositionSelectByTicket(ticket))
         continue;
      string symbol = PositionGetString(POSITION_SYMBOL);
      bool buy = PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY;
      double entry = BmToTick(symbol, PositionGetDouble(POSITION_PRICE_OPEN));
      double sl = PositionGetDouble(POSITION_SL), tp = PositionGetDouble(POSITION_TP);
      double half_tick = SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_SIZE) / 2;
      if(sl != 0 && (buy ? sl >= entry - half_tick : sl <= entry + half_tick))
         continue;                            // ya en la entrada o mejor
      MqlTick tick;
      if(!SymbolInfoTick(symbol, tick))
         continue;
      double exit_price = buy ? tick.bid : tick.ask;
      if(buy ? exit_price > entry : exit_price < entry)
        {
         MqlTradeResult moved;
         if(!BmSetProtection(ticket, symbol, PositionGetInteger(POSITION_MAGIC), entry, tp, moved))
           {
            ulong now = GetTickCount64();
            if(g_bm_guard_problem_ms == 0 || now - g_bm_guard_problem_ms >= 60000)
              {
               g_bm_guard_problem_ms = now;
               PrintFormat("BlastMasterExecutor: plan %I64d half B: stop not moved to the entry %s: %s (%s); "
                           "retried every second", plan, BmPrice(symbol, entry), BmRetcodeName(moved.retcode),
                           BmPrintable(moved.comment));
              }
            continue;
           }
         BmFields extra;
         BmFieldsReset(extra);
         BmAdd(extra, "ticket", IntegerToString((long)ticket));
         BmAdd(extra, "sl", BmPrice(symbol, entry));
         BmAdd(extra, "price", BmPrice(symbol, exit_price));
         BmEmit(dir, "sl_to_entry", plan, "B", extra);
         PrintFormat("BlastMasterExecutor: plan %I64d half B: stop moved to the entry %s (price %s)", plan,
                     BmPrice(symbol, entry), BmPrice(symbol, exit_price));
         continue;
        }
      BmCloseWithEvent(dir, ticket, plan, BM_HALF_B, "breakeven_missed",
                       StringFormat("price %s already past the entry %s", BmPrice(symbol, exit_price),
                                    BmPrice(symbol, entry)));
     }
  }

#endif
//+------------------------------------------------------------------+
