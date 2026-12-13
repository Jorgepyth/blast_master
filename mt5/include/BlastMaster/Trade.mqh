//+------------------------------------------------------------------+
//| Trade.mqh - la colocacion de las dos mitades y su proteccion      |
//| (spec 003, T63 a T66; RF-29 a RF-34, RF-36, RF-37, RF-39, RF-43). |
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
//| entrada cuando la mitad A se cierra por su objetivo (o, si A      |
//| nunca entro, cuando el precio llega a una unidad de ganancia), o  |
//| cierra B si el precio ya paso la entrada (T64, T65; RF-30, RF-34, |
//| RF-36; plan 3.7). Nada queda en memoria: todo sale de la cuenta,  |
//| asi que despues de un reinicio retoma sin repetir nada. Nunca     |
//| cierra por el fin de semana ni por el cierre diario (RF-39).      |
//|                                                                   |
//| En la cuenta demo la colocacion y el cierre estan encendidos desde|
//| T76 (BM_DEMO_PLACEMENT_ENABLED): opera en el probador y en la     |
//| demo, nunca en otra cuenta. Desde T66 tambien anuncia los cierres que no hizo el    |
//| programa (stop, objetivos, falta de margen, a mano), los cambios  |
//| a mano, el deslizamiento y el llenado parcial.                    |
//+------------------------------------------------------------------+
#ifndef BLASTMASTER_TRADE_MQH
#define BLASTMASTER_TRADE_MQH

#include "Channel.mqh"
#include "Magic.mqh"
#include "Status.mqh"
#include "Requests.mqh"
#include "Events.mqh"
#include "Checks.mqh"

const bool   BM_DEMO_PLACEMENT_ENABLED = true;    // T76 (2026-11-27): encendida. Solo la cuenta demo (el programa no arranca en otra)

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
//| Abre una mitad a mercado. true si quedo una posicion. requested:  |
//| el precio y el volumen enviados. En la prueba de T66 del probador |
//| (InpTesterRejectPlan) el plan elegido sale con el doble del       |
//| volumen maximo del activo, para que el broker lo rechace.         |
//+------------------------------------------------------------------+
long g_bm_tester_reject_plan = 0;

bool BmOpenHalf(const BmOrder &order, const int half_code, const bool attach, MqlTradeResult &result,
                double &requested_price, double &requested_volume)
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
   if(g_bm_tester_reject_plan != 0 && order.plan_number == g_bm_tester_reject_plan && MQLInfoInteger(MQL_TESTER))
      request.volume = 2 * SymbolInfoDouble(order.symbol, SYMBOL_VOLUME_MAX);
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
   requested_price = request.price;
   requested_volume = request.volume;
   bool sent = OrderSend(request, result);
   return(sent && (result.retcode == TRADE_RETCODE_DONE || result.retcode == TRADE_RETCODE_DONE_PARTIAL));
  }

//+------------------------------------------------------------------+
//| El primer objetivo con el precio real de la mitad A (RF-31):      |
//| entrada +- una unidad, sin pasar del objetivo final (RF-9). Sin   |
//| parcial (tp_a = tp_b), el objetivo final.                         |
//+------------------------------------------------------------------+
double BmFirstTarget(const BmOrder &order, const double entry)
  {
   if(BmSame(order.tp_a, order.tp_b))
      return(BmToTick(order.symbol, order.tp_b));
   double unit = MathAbs(entry - order.stop);
   double target = order.side == "buy" ? MathMin(entry + unit, order.tp_b) : MathMax(entry - unit, order.tp_b);
   return(BmToTick(order.symbol, target));
  }

//+------------------------------------------------------------------+
//| Coloca las dos mitades de una orden ya marcada procesada y deja   |
//| sus eventos. attach = false solo en la prueba de T63 del          |
//| probador (InpTesterNoProtection): las mitades salen sin stop ni   |
//| objetivo. only_b = true solo en la prueba de T65 del probador     |
//| (InpTesterOnlyHalfB): la mitad A no se envia y queda rechazada,   |
//| como si la hubiera rechazado el broker.                           |
//|                                                                   |
//| Con el precio real (RF-31): si la mitad A se lleno a otro precio  |
//| que el enviado, su objetivo se recalcula (tp_recalculated); cada  |
//| filled lleva el precio enviado y el riesgo real de su mitad, y si |
//| el de las dos pasa el riesgo del plan sobre el balance queda      |
//| risk_warning, sin cerrar nada. Un llenado parcial (RF-32) se      |
//| conserva con el mismo stop y objetivo, y filled lo dice           |
//| (requested_volume).                                               |
//+------------------------------------------------------------------+
void BmPlace(const string dir, const BmOrder &order, const bool attach, const bool only_b)
  {
   bool   filled[2];
   uint   code[2];
   string note[2];
   ulong  deal[2];
   double asked[2], asked_volume[2];
   for(int h = 0; h < 2; h++)
     {
      MqlTradeResult result;
      ResetLastError();
      asked[h] = 0;
      asked_volume[h] = order.volume_half;
      if(h == 0 && only_b)
        {
         filled[h] = false;
         code[h] = TRADE_RETCODE_REJECT;
         deal[h] = 0;
         note[h] = "tester: half A not sent (T65 test)";
         continue;
        }
      filled[h] = BmOpenHalf(order, h == 0 ? BM_HALF_A : BM_HALF_B, attach, result, asked[h], asked_volume[h]);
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
   double half_tick = SymbolInfoDouble(order.symbol, SYMBOL_TRADE_TICK_SIZE) / 2;
   double risk_total = 0;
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
      double price = 0, volume = 0;
      bool have_deal = BmSelectDeal(deal[h]);
      datetime deal_time = have_deal ? (datetime)(HistoryDealGetInteger(deal[h], DEAL_TIME) - BmServerOffsetSeconds()) : 0;
      if(have_deal)
        {
         position = (ulong)HistoryDealGetInteger(deal[h], DEAL_POSITION_ID);
         price = HistoryDealGetDouble(deal[h], DEAL_PRICE);
         volume = HistoryDealGetDouble(deal[h], DEAL_VOLUME);
         BmAdd(extra, "ticket", IntegerToString((long)position));
         BmAdd(extra, "deal", IntegerToString((long)deal[h]));
         BmAdd(extra, "price", BmPrice(order.symbol, price));
         BmAdd(extra, "volume", BmNum(volume, 8));
         BmAdd(extra, "commission", DoubleToString(HistoryDealGetDouble(deal[h], DEAL_COMMISSION), 2));
         BmAdd(extra, "requested", BmPrice(order.symbol, asked[h]));
         if(volume < asked_volume[h] - 1e-9)
            BmAdd(extra, "requested_volume", BmNum(asked_volume[h], 8));
         double risk = (MathAbs(price - order.stop) * order.contract_size + order.commission_per_lot) * volume;
         risk_total += risk;
         BmAdd(extra, "risk", DoubleToString(risk, 2));
        }
      else
         BmAdd(extra, "deal", IntegerToString((long)deal[h]) + " not in the history yet");
      if(position != 0 && PositionSelectByTicket(position))
        {
         BmAdd(extra, "sl", BmPrice(order.symbol, PositionGetDouble(POSITION_SL)));
         BmAdd(extra, "tp", BmPrice(order.symbol, PositionGetDouble(POSITION_TP)));
        }
      BmAdd(extra, "deal_reason", "expert");
      if(have_deal)
        {
         BmEmitUid(dir, deal_time, "ea-deal-" + IntegerToString((long)deal[h]), "filled", order.plan_number, half, extra);
         PrintFormat("BlastMasterExecutor: plan %I64d half %s filled: %s %s at %s, stop %s, target %s",
                     order.plan_number, half, order.side, BmGet(extra, "volume"), BmGet(extra, "price"),
                     BmGet(extra, "sl"), BmGet(extra, "tp"));
        }
      else                                    // sin la transaccion no hay precio: la revision de cada segundo lo anuncia
         PrintFormat("BlastMasterExecutor: plan %I64d half %s filled, waiting for its deal in the history",
                     order.plan_number, half);
      if(half_code != BM_HALF_A || position == 0 || MathAbs(price - asked[h]) < half_tick ||
         !PositionSelectByTicket(position) || PositionGetDouble(POSITION_TP) == 0)
         continue;
      double target = BmFirstTarget(order, price);
      if(MathAbs(target - PositionGetDouble(POSITION_TP)) < half_tick)
         continue;
      MqlTradeResult moved;
      BmFields slip;
      BmFieldsReset(slip);
      BmAdd(slip, "ticket", IntegerToString((long)position));
      BmAdd(slip, "requested", BmPrice(order.symbol, asked[h]));
      BmAdd(slip, "price", BmPrice(order.symbol, price));
      BmAdd(slip, "tp", BmPrice(order.symbol, target));
      if(!BmSetProtection(position, order.symbol, PositionGetInteger(POSITION_MAGIC), PositionGetDouble(POSITION_SL),
                          target, moved))
         BmAdd(slip, "detail", "not set: " + BmRetcodeName(moved.retcode));
      BmEmit(dir, "tp_recalculated", order.plan_number, "A", slip);
      PrintFormat("BlastMasterExecutor: plan %I64d half A filled at %s instead of %s: first target %s%s",
                  order.plan_number, BmPrice(order.symbol, price), BmPrice(order.symbol, asked[h]),
                  BmPrice(order.symbol, target), BmGet(slip, "detail") == "" ? "" : " (" + BmGet(slip, "detail") + ")");
     }
   double cap = order.risk_pct / 100.0 * AccountInfoDouble(ACCOUNT_BALANCE);
   if(risk_total > cap + 1e-9)
     {
      BmFields warn;
      BmFieldsReset(warn);
      BmAdd(warn, "risk", DoubleToString(risk_total, 2));
      BmAdd(warn, "cap", DoubleToString(cap, 2));
      BmEmit(dir, "risk_warning", order.plan_number, "", warn);
      PrintFormat("BlastMasterExecutor: plan %I64d real risk %s is above %s (%s%% of the balance); nothing is closed "
                  "(RF-31)", order.plan_number, DoubleToString(risk_total, 2), DoubleToString(cap, 2),
                  BmNum(order.risk_pct, 4));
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
bool BmClosePosition(const ulong ticket, const string kind, MqlTradeResult &result)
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
   request.comment = "bm " + kind;               // la revision de cada segundo lo lee si el evento se pierde (T76a)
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
   if(!BmClosePosition(ticket, kind, closed))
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
   if(!BmSelectDeal(closed.deal))               // sin la transaccion no hay precio: la revision de cada segundo lo anuncia
     {
      PrintFormat("BlastMasterExecutor: plan %I64d half %s closed (%s), waiting for its deal in the history", plan,
                  BmHalfName(half_code), kind);
      return(true);
     }
   BmFields extra;
   BmFieldsReset(extra);
   BmAdd(extra, "ticket", IntegerToString((long)ticket));
   BmAdd(extra, "deal", IntegerToString((long)closed.deal));
   BmAdd(extra, "price", BmPrice(symbol, HistoryDealGetDouble(closed.deal, DEAL_PRICE)));
   BmAdd(extra, "volume", BmNum(HistoryDealGetDouble(closed.deal, DEAL_VOLUME), 8));
   BmAdd(extra, "profit", DoubleToString(HistoryDealGetDouble(closed.deal, DEAL_PROFIT), 2));
   BmAdd(extra, "commission", DoubleToString(HistoryDealGetDouble(closed.deal, DEAL_COMMISSION), 2));
   BmAdd(extra, "swap", DoubleToString(HistoryDealGetDouble(closed.deal, DEAL_SWAP), 2));
   BmAdd(extra, "deal_reason", "expert");
   BmAdd(extra, "detail", detail);
   datetime at = (datetime)(HistoryDealGetInteger(closed.deal, DEAL_TIME) - BmServerOffsetSeconds());
   BmEmitUid(dir, at, "ea-deal-" + IntegerToString((long)closed.deal), kind, plan, BmHalfName(half_code), extra);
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
//| Que paso con la mitad A de un plan, segun el historial desde      |
//| since: nunca entro, sigue abierta, se cerro por su objetivo (y a  |
//| que hora) o se cerro de otro modo. Sin memoria propia: sirve      |
//| igual despues de un reinicio (RF-36).                             |
//+------------------------------------------------------------------+
#define BM_A_NONE    0
#define BM_A_OPEN    1
#define BM_A_TARGET  2
#define BM_A_OTHER   3

int BmHalfAState(const long plan, const datetime since, datetime &closed_at)
  {
   long magic_a = BmMagicFor(plan, BM_HALF_A);
   if(!HistorySelect(since, TimeTradeServer() + 86400))
      return(BM_A_OPEN);                      // sin historial no se decide nada: la vuelta siguiente
   long position = -1;
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong deal = HistoryDealGetTicket(i);
      if(deal != 0 && HistoryDealGetInteger(deal, DEAL_MAGIC) == magic_a &&
         HistoryDealGetInteger(deal, DEAL_ENTRY) == DEAL_ENTRY_IN)
         position = HistoryDealGetInteger(deal, DEAL_POSITION_ID);
     }
   if(position < 0)
      return(BM_A_NONE);
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong deal = HistoryDealGetTicket(i);
      if(deal == 0 || HistoryDealGetInteger(deal, DEAL_POSITION_ID) != position ||
         HistoryDealGetInteger(deal, DEAL_ENTRY) != DEAL_ENTRY_OUT)
         continue;
      if(HistoryDealGetInteger(deal, DEAL_REASON) != DEAL_REASON_TP)
         return(BM_A_OTHER);
      closed_at = (datetime)HistoryDealGetInteger(deal, DEAL_TIME);
      return(BM_A_TARGET);
     }
   return(BM_A_OPEN);
  }

//+------------------------------------------------------------------+
//| Si el precio de salida llego a una unidad de ganancia desde el    |
//| llenado (RF-34): el precio actual y las velas de 1 minuto desde   |
//| el minuto siguiente al llenado, asi cuenta tambien lo que paso    |
//| con el programa caido (RF-36). Las velas son del precio de venta: |
//| en una venta se les suma su spread.                               |
//+------------------------------------------------------------------+
bool BmReachedOneUnit(const string symbol, const bool buy, const double entry, const double unit,
                      const datetime opened, const MqlTick &tick, datetime &reached_at)
  {
   double target = buy ? entry + unit : entry - unit;
   if(buy ? tick.bid >= target : tick.ask <= target)
     {
      reached_at = TimeTradeServer();
      return(true);
     }
   MqlRates rates[];
   double point = SymbolInfoDouble(symbol, SYMBOL_POINT);
   int count = CopyRates(symbol, PERIOD_M1, opened - opened % 60 + 60, TimeTradeServer(), rates);
   for(int i = 0; i < count; i++)
      if(buy ? rates[i].high >= target : rates[i].low + rates[i].spread * point <= target)
        {
         reached_at = rates[i].time;
         return(true);
        }
   return(false);
  }

//+------------------------------------------------------------------+
//| Cada segundo: la mitad B (RF-30, RF-34, RF-36; plan 3.7). Se      |
//| gestiona cuando la mitad A se cerro por su objetivo o, si A nunca |
//| entro, cuando el precio llego a una unidad de ganancia. Si el     |
//| stop ya esta en la entrada o mejor, no hace nada. Si el precio de |
//| salida de B (el de venta en una compra) esta del lado bueno de la |
//| entrada, mueve el stop a la entrada (sl_to_entry); si no, cierra  |
//| B a mercado (breakeven_missed). Si el broker rechaza el stop, lo  |
//| reintenta en la vuelta siguiente y cierra solo si el precio cruza |
//| la entrada. Todo sale de la cuenta en cada vuelta: despues de un  |
//| reinicio retoma igual y no repite nada (RF-36). delay_s > 0 solo  |
//| en la prueba de T64 del probador: espera esos segundos desde el   |
//| cierre de A, como un programa que tarda.                          |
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
      string symbol = PositionGetString(POSITION_SYMBOL);
      bool buy = PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY;
      datetime opened = (datetime)PositionGetInteger(POSITION_TIME);
      double entry = BmToTick(symbol, PositionGetDouble(POSITION_PRICE_OPEN));
      double sl = PositionGetDouble(POSITION_SL), tp = PositionGetDouble(POSITION_TP);
      long magic = PositionGetInteger(POSITION_MAGIC);
      double half_tick = SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_SIZE) / 2;
      if(sl == 0 || (buy ? sl >= entry - half_tick : sl <= entry + half_tick))
         continue;                            // sin stop (BmGuardProtection) o ya en la entrada o mejor
      MqlTick tick;
      if(!SymbolInfoTick(symbol, tick))
         continue;
      datetime moment;
      string trigger;
      int a_state = BmHalfAState(plan, opened - 3600, moment);
      if(a_state == BM_A_TARGET)
        {
         if(TimeTradeServer() < moment + delay_s)
            continue;
         trigger = "first_target";
        }
      else
         if(a_state == BM_A_NONE)
           {
            BmOrder order;
            double stop = BmReadProcessed(dir, plan, order) ? order.stop : sl;
            if(!BmReachedOneUnit(symbol, buy, entry, MathAbs(entry - stop), opened, tick, moment))
               continue;
            trigger = "one_unit";
           }
         else
            continue;
      double exit_price = buy ? tick.bid : tick.ask;
      string when = trigger + " at " + BmServerText(moment);
      if(buy ? exit_price > entry : exit_price < entry)
        {
         MqlTradeResult moved;
         if(!BmSetProtection(ticket, symbol, magic, entry, tp, moved))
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
         BmAdd(extra, "trigger", when);
         BmEmit(dir, "sl_to_entry", plan, "B", extra);
         PrintFormat("BlastMasterExecutor: plan %I64d half B: stop moved to the entry %s (price %s; %s)", plan,
                     BmPrice(symbol, entry), BmPrice(symbol, exit_price), when);
         continue;
        }
      BmCloseWithEvent(dir, ticket, plan, BM_HALF_B, "breakeven_missed",
                       StringFormat("price %s already past the entry %s (%s)", BmPrice(symbol, exit_price),
                                    BmPrice(symbol, entry), when));
     }
  }

//+------------------------------------------------------------------+
//| Cada segundo: las transacciones propias de los ultimos 30 dias    |
//| del historial que todavia no se anunciaron, cada una una vez, con |
//| su uid ea-deal-<transaccion> y la hora de la transaccion (RF-37,  |
//| RF-43; T76a). Entradas: filled. Cierres: por el stop, stop; por   |
//| el objetivo, first_target (A) o final_target (B); por falta de    |
//| margen, stop_out; a mano o por otro motivo, manual_intervention   |
//| con action=close; los que hizo el programa (motivo expert), el    |
//| que dice su comentario (protection_failed o breakeven_missed).    |
//| Lo que el programa ya anuncio al hacerlo no se repite; lo que se  |
//| perdio (cola vaciada por un reinicio) vuelve a salir de aca, y    |
//| blast_master descarta el repetido por su uid.                     |
//+------------------------------------------------------------------+
void BmReportCloses(const string dir)
  {
   datetime now = TimeTradeServer();
   if(!HistorySelect(now - 30 * 86400, now + 86400))
      return;
   long offset = BmServerOffsetSeconds();
// El cierre hecho a mano en la terminal queda con DEAL_MAGIC = 0 (la orden manual no tiene numero magico):
// el numero de la posicion se toma de la transaccion de entrada de la misma posicion (T76, hallazgo del
// 2026-11-30: un cierre manual de una mitad propia no se anunciaba).
   long in_positions[];
   long in_magics[];
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong opened = HistoryDealGetTicket(i);
      if(opened == 0 || HistoryDealGetInteger(opened, DEAL_ENTRY) != DEAL_ENTRY_IN)
         continue;
      int n = ArraySize(in_positions);
      ArrayResize(in_positions, n + 1);
      ArrayResize(in_magics, n + 1);
      in_positions[n] = HistoryDealGetInteger(opened, DEAL_POSITION_ID);
      in_magics[n] = HistoryDealGetInteger(opened, DEAL_MAGIC);
     }
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong deal = HistoryDealGetTicket(i);
      if(deal == 0)
         continue;
      long plan;
      int half_code;
      long deal_magic = HistoryDealGetInteger(deal, DEAL_MAGIC);
      if(!BmDecodeMagic(deal_magic, plan, half_code))
        {
         long position_id = HistoryDealGetInteger(deal, DEAL_POSITION_ID);
         bool found = false;
         for(int k = 0; k < ArraySize(in_positions) && !found; k++)
            if(in_positions[k] == position_id && BmDecodeMagic(in_magics[k], plan, half_code))
               found = true;
         if(!found)
            continue;
        }
      long entry = HistoryDealGetInteger(deal, DEAL_ENTRY);
      long reason = HistoryDealGetInteger(deal, DEAL_REASON);
      bool opening = entry == DEAL_ENTRY_IN;
      if(!opening && entry != DEAL_ENTRY_OUT && entry != DEAL_ENTRY_OUT_BY)
         continue;
      string uid = "ea-deal-" + IntegerToString((long)deal);
      if(BmWasReported(uid))
         continue;
      string kind = "manual_intervention";
      string detail = "";
      if(opening)
         kind = "filled";
      else
         if(reason == DEAL_REASON_EXPERT)
           {
            string comment = HistoryDealGetString(deal, DEAL_COMMENT);
            if(StringFind(comment, "bm protection_failed") == 0)
               kind = "protection_failed";
            else
               if(StringFind(comment, "bm breakeven_missed") == 0)
                  kind = "breakeven_missed";
               else
                  continue;                   // un cierre del programa sin su comentario: no se sabe cual fue
            detail = "announced again from the history";
           }
         else
            if(reason == DEAL_REASON_SL)
               kind = "stop";
            else
               if(reason == DEAL_REASON_TP)
                  kind = half_code == BM_HALF_A ? "first_target" : "final_target";
               else
                  if(reason == DEAL_REASON_SO || reason == DEAL_REASON_VMARGIN)
                     kind = "stop_out";
      string symbol = HistoryDealGetString(deal, DEAL_SYMBOL);
      BmFields extra;
      BmFieldsReset(extra);
      if(kind == "manual_intervention")
         BmAdd(extra, "action", "close");
      BmAdd(extra, "ticket", IntegerToString(HistoryDealGetInteger(deal, DEAL_POSITION_ID)));
      BmAdd(extra, "deal", IntegerToString((long)deal));
      BmAdd(extra, "price", BmPrice(symbol, HistoryDealGetDouble(deal, DEAL_PRICE)));
      BmAdd(extra, "volume", BmNum(HistoryDealGetDouble(deal, DEAL_VOLUME), 8));
      if(!opening)
         BmAdd(extra, "profit", DoubleToString(HistoryDealGetDouble(deal, DEAL_PROFIT), 2));
      BmAdd(extra, "commission", DoubleToString(HistoryDealGetDouble(deal, DEAL_COMMISSION), 2));
      if(!opening)
         BmAdd(extra, "swap", DoubleToString(HistoryDealGetDouble(deal, DEAL_SWAP), 2));
      BmAdd(extra, "deal_reason", BmDealReasonText(reason));
      if(detail != "" || opening)
         BmAdd(extra, "detail", opening ? "announced again from the history" : detail);
      datetime at = (datetime)(HistoryDealGetInteger(deal, DEAL_TIME) - offset);
      BmEmitUid(dir, at, uid, kind, plan, BmHalfName(half_code), extra);
      PrintFormat("BlastMasterExecutor: plan %I64d half %s deal %I64u announced from the history: %s", plan,
                  BmHalfName(half_code), deal, kind);
     }
  }

//+------------------------------------------------------------------+
//| Si un precio es uno de los que pone el programa.                  |
//+------------------------------------------------------------------+
bool BmIsOneOf(const double value, const double a, const double b, const double tolerance)
  {
   return(MathAbs(value - a) < tolerance || MathAbs(value - b) < tolerance);
  }

//+------------------------------------------------------------------+
//| Cada segundo: una posicion propia con un stop o un objetivo que   |
//| el programa no puso (cambiado a mano; RF-43) deja                 |
//| manual_intervention con action=modify, una vez por cada           |
//| combinacion (uid ea-mod-<posicion>-<stop>-<objetivo>). Nunca lo   |
//| deshace ni bloquea nada. Los del programa: el stop de la orden o, |
//| en la mitad B, la entrada; el objetivo de la orden o, en la A, el |
//| recalculado con el precio real. Sin stop u objetivo se ocupa      |
//| BmGuardProtection.                                                |
//+------------------------------------------------------------------+
void BmReportManualChanges(const string dir)
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      long plan;
      int half_code;
      if(!BmDecodeMagic(PositionGetInteger(POSITION_MAGIC), plan, half_code))
         continue;
      string symbol = PositionGetString(POSITION_SYMBOL);
      double sl = PositionGetDouble(POSITION_SL), tp = PositionGetDouble(POSITION_TP);
      double open = PositionGetDouble(POSITION_PRICE_OPEN);
      BmOrder order;
      if(sl == 0 || tp == 0 || !BmReadProcessed(dir, plan, order))
         continue;
      double tolerance = SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_SIZE) / 2;
      double stop = BmToTick(symbol, order.stop);
      bool sl_ok = BmIsOneOf(sl, stop, half_code == BM_HALF_B ? BmToTick(symbol, open) : stop, tolerance);
      bool tp_ok = half_code == BM_HALF_A ? BmIsOneOf(tp, BmToTick(symbol, order.tp_a), BmFirstTarget(order, open),
                                                     tolerance)
                                          : BmIsOneOf(tp, BmToTick(symbol, order.tp_b), BmToTick(symbol, order.tp_b),
                                                     tolerance);
      if(sl_ok && tp_ok)
         continue;
      string uid = "ea-mod-" + IntegerToString((long)ticket) + "-" + BmPrice(symbol, sl) + "-" + BmPrice(symbol, tp);
      if(BmWasReported(uid))
         continue;
      BmFields extra;
      BmFieldsReset(extra);
      BmAdd(extra, "action", "modify");
      BmAdd(extra, "ticket", IntegerToString((long)ticket));
      BmAdd(extra, "sl", BmPrice(symbol, sl));
      BmAdd(extra, "tp", BmPrice(symbol, tp));
      BmEmitUid(dir, 0, uid, "manual_intervention", plan, BmHalfName(half_code), extra);
      PrintFormat("BlastMasterExecutor: plan %I64d half %s: stop %s / target %s were not set by the program "
                  "(manual_intervention, RF-43)", plan, BmHalfName(half_code), BmPrice(symbol, sl), BmPrice(symbol, tp));
     }
  }

#endif
//+------------------------------------------------------------------+
