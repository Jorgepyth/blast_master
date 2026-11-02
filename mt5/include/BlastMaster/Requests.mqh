//+------------------------------------------------------------------+
//| Requests.mqh - pedidos de blast_master y sus respuestas (spec     |
//| 003, T61; RF-6, RF-38, RF-44; plan 2.4). Es el lado MQL5 de       |
//| Channel.request de tools/execution_channel.py.                    |
//|                                                                   |
//| blast_master escribe requests\<id>.txt y espera                   |
//| responses\<id>.txt; despues borra los dos. Dos pedidos:           |
//| - candles_1m (symbol, from_utc, to_utc): las velas de 1 minuto    |
//|   que abren entre las dos horas, en UTC, como                     |
//|   candle.<n>=hora,apertura,maximo,minimo,cierre;                  |
//| - deals (since_utc): las transacciones de la cuenta desde esa     |
//|   hora, como deal.<n>.<dato>.                                     |
//| La respuesta lleva request_id, kind, status=ok|error y count. Un  |
//| pedido que no se puede leer no se responde: blast_master espera   |
//| su tiempo maximo y no envia nada (lado seguro). Las horas del     |
//| servidor se pasan a UTC con el desfase en vivo.                   |
//+------------------------------------------------------------------+
#ifndef BLASTMASTER_REQUESTS_MQH
#define BLASTMASTER_REQUESTS_MQH

#include "Channel.mqh"
#include "Status.mqh"

const string BM_REQUESTS_DIR     = "requests";
const string BM_RESPONSES_DIR    = "responses";
const string BM_REQUEST_CANDLES  = "candles_1m";
const string BM_REQUEST_DEALS    = "deals";
const int    BM_MAX_CANDLES      = 5000;     // unos 3.5 dias de velas de 1 minuto

//+------------------------------------------------------------------+
//| 2026-11-02T12:45:20Z -> datetime UTC; false si no tiene esa forma.|
//+------------------------------------------------------------------+
bool BmParseUtc(const string text, datetime &moment)
  {
   if(StringLen(text) != 20 || StringSubstr(text, 10, 1) != "T" || StringSubstr(text, 19, 1) != "Z")
      return(false);
   string local = StringSubstr(text, 0, 10) + " " + StringSubstr(text, 11, 8);
   StringReplace(local, "-", ".");
   moment = StringToTime(local);
   return(moment > 0 && BmUtcText(moment) == text);
  }

//+------------------------------------------------------------------+
//| Texto de una transaccion apto para el canal: ASCII imprimible.    |
//+------------------------------------------------------------------+
string BmPrintable(const string text)
  {
   string out = text;
   for(int i = 0; i < StringLen(out); i++)
     {
      ushort c = StringGetCharacter(out, i);
      if(c < 32 || c > 126)
         StringSetCharacter(out, i, '?');
     }
   return(out);
  }

//+------------------------------------------------------------------+
string BmDealTypeText(const long type)
  {
   switch((int)type)
     {
      case DEAL_TYPE_BUY:
         return("buy");
      case DEAL_TYPE_SELL:
         return("sell");
      case DEAL_TYPE_BALANCE:
         return("balance");
      case DEAL_TYPE_CREDIT:
         return("credit");
      case DEAL_TYPE_CHARGE:
         return("charge");
      case DEAL_TYPE_CORRECTION:
         return("correction");
      case DEAL_TYPE_BONUS:
         return("bonus");
      case DEAL_TYPE_COMMISSION:
      case DEAL_TYPE_COMMISSION_DAILY:
      case DEAL_TYPE_COMMISSION_MONTHLY:
      case DEAL_TYPE_COMMISSION_AGENT_DAILY:
      case DEAL_TYPE_COMMISSION_AGENT_MONTHLY:
         return("commission");
      case DEAL_TYPE_INTEREST:
         return("interest");
      case DEAL_DIVIDEND:
         return("dividend");
      case DEAL_TAX:
         return("tax");
     }
   return("other");
  }

//+------------------------------------------------------------------+
string BmDealEntryText(const long entry)
  {
   if(entry == DEAL_ENTRY_IN)
      return("in");
   if(entry == DEAL_ENTRY_OUT)
      return("out");
   if(entry == DEAL_ENTRY_INOUT)
      return("inout");
   return("out_by");
  }

//+------------------------------------------------------------------+
string BmDealReasonText(const long reason)
  {
   switch((int)reason)
     {
      case DEAL_REASON_CLIENT:
         return("client");
      case DEAL_REASON_MOBILE:
         return("mobile");
      case DEAL_REASON_WEB:
         return("web");
      case DEAL_REASON_EXPERT:
         return("expert");
      case DEAL_REASON_SL:
         return("sl");
      case DEAL_REASON_TP:
         return("tp");
      case DEAL_REASON_SO:
         return("so");
      case DEAL_REASON_ROLLOVER:
         return("rollover");
      case DEAL_REASON_VMARGIN:
         return("vmargin");
      case DEAL_REASON_SPLIT:
         return("split");
     }
   return("other");
  }

//+------------------------------------------------------------------+
//| Las velas de 1 minuto entre dos horas UTC.                        |
//+------------------------------------------------------------------+
bool BmAnswerCandles(const BmFields &request, BmFields &response, string &error)
  {
   string symbol = BmGet(request, "symbol");
   datetime from_utc, to_utc;
   if(symbol == "" || !BmParseUtc(BmGet(request, "from_utc"), from_utc) ||
      !BmParseUtc(BmGet(request, "to_utc"), to_utc) || to_utc < from_utc)
     {
      error = "bad request: symbol, from_utc and to_utc are needed";
      return(false);
     }
   if(!SymbolSelect(symbol, true))
     {
      error = "unknown symbol " + symbol;
      return(false);
     }
   long offset = BmServerOffsetSeconds();
   MqlRates rates[];
   ResetLastError();
   int count = CopyRates(symbol, PERIOD_M1, (datetime)(from_utc + offset), (datetime)(to_utc + offset), rates);
   if(count < 0)
     {
      if(GetLastError() == ERR_HISTORY_NOT_FOUND || GetLastError() == 0)
         count = 0;                          // ninguna vela en el intervalo
      else
        {
         error = StringFormat("CopyRates failed (error %d)", GetLastError());
         return(false);
        }
     }
   if(count > BM_MAX_CANDLES)
     {
      error = StringFormat("%d candles: more than %d", count, BM_MAX_CANDLES);
      return(false);
     }
   int digits = (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS);
   BmAdd(response, "count", IntegerToString(count));
   for(int i = 0; i < count; i++)
      BmAdd(response, "candle." + IntegerToString(i + 1),
            BmUtcText((datetime)(rates[i].time - offset)) + "," + DoubleToString(rates[i].open, digits) + "," +
            DoubleToString(rates[i].high, digits) + "," + DoubleToString(rates[i].low, digits) + "," +
            DoubleToString(rates[i].close, digits));
   return(true);
  }

//+------------------------------------------------------------------+
//| Las transacciones de la cuenta desde una hora UTC.                |
//+------------------------------------------------------------------+
bool BmAnswerDeals(const BmFields &request, BmFields &response, string &error)
  {
   datetime since_utc;
   if(!BmParseUtc(BmGet(request, "since_utc"), since_utc))
     {
      error = "bad request: since_utc is needed";
      return(false);
     }
   long offset = BmServerOffsetSeconds();
   if(!HistorySelect((datetime)(since_utc + offset), TimeTradeServer() + 86400))
     {
      error = StringFormat("HistorySelect failed (error %d)", GetLastError());
      return(false);
     }
   int total = HistoryDealsTotal();
   int n = 0;
   BmFields deals;
   BmFieldsReset(deals);
   for(int i = 0; i < total; i++)
     {
      ulong ticket = HistoryDealGetTicket(i);
      if(ticket == 0)
         continue;
      n++;
      string p = "deal." + IntegerToString(n) + ".";
      string symbol = HistoryDealGetString(ticket, DEAL_SYMBOL);
      int digits = symbol == "" ? 2 : (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS);
      BmAdd(deals, p + "ticket", IntegerToString((long)ticket));
      BmAdd(deals, p + "time", BmUtcText((datetime)(HistoryDealGetInteger(ticket, DEAL_TIME) - offset)));
      BmAdd(deals, p + "type", BmDealTypeText(HistoryDealGetInteger(ticket, DEAL_TYPE)));
      BmAdd(deals, p + "entry", BmDealEntryText(HistoryDealGetInteger(ticket, DEAL_ENTRY)));
      if(symbol != "")
         BmAdd(deals, p + "symbol", BmPrintable(symbol));
      BmAdd(deals, p + "volume", BmNum(HistoryDealGetDouble(ticket, DEAL_VOLUME), 8));
      BmAdd(deals, p + "price", DoubleToString(HistoryDealGetDouble(ticket, DEAL_PRICE), digits));
      BmAdd(deals, p + "profit", DoubleToString(HistoryDealGetDouble(ticket, DEAL_PROFIT), 2));
      BmAdd(deals, p + "commission", DoubleToString(HistoryDealGetDouble(ticket, DEAL_COMMISSION), 2));
      BmAdd(deals, p + "swap", DoubleToString(HistoryDealGetDouble(ticket, DEAL_SWAP), 2));
      BmAdd(deals, p + "fee", DoubleToString(HistoryDealGetDouble(ticket, DEAL_FEE), 2));
      BmAdd(deals, p + "magic", IntegerToString(HistoryDealGetInteger(ticket, DEAL_MAGIC)));
      BmAdd(deals, p + "position_id", IntegerToString(HistoryDealGetInteger(ticket, DEAL_POSITION_ID)));
      BmAdd(deals, p + "reason", BmDealReasonText(HistoryDealGetInteger(ticket, DEAL_REASON)));
      string comment = HistoryDealGetString(ticket, DEAL_COMMENT);
      if(comment != "")
         BmAdd(deals, p + "comment", BmPrintable(comment));
     }
   BmAdd(response, "count", IntegerToString(n));
   for(int i = 0; i < deals.count; i++)
      BmAdd(response, deals.keys[i], deals.values[i]);
   return(true);
  }

//+------------------------------------------------------------------+
//| Responde los pedidos sin respuesta. Devuelve cuantos respondio.   |
//| problem dice el ultimo que no se pudo leer, si hubo.              |
//+------------------------------------------------------------------+
int BmAnswerRequests(const string dir, string &problem)
  {
   problem = "";
   string folder = dir + "\\" + BM_REQUESTS_DIR;
   string name;
   long search = FileFindFirst(folder + "\\*.txt", name, FILE_COMMON);
   if(search == INVALID_HANDLE)
      return(0);
   string names[];
   int found = 0;
   do
     {
      ArrayResize(names, found + 1);
      names[found++] = name;
     }
   while(FileFindNext(search, name));
   FileFindClose(search);
   FolderCreate(dir + "\\" + BM_RESPONSES_DIR, FILE_COMMON);
   int answered = 0;
   for(int i = 0; i < found; i++)
     {
      string id = StringSubstr(names[i], 0, StringLen(names[i]) - 4);
      if(FileIsExist(dir + "\\" + BM_RESPONSES_DIR + "\\" + names[i], FILE_COMMON))
         continue;
      BmFields request, response;
      string read_problem;
      if(!BmReadMessage(folder, names[i], request, read_problem))
        {
         problem = names[i] + ": " + read_problem;
         continue;
        }
      string kind = BmGet(request, "kind");
      BmFieldsReset(response);
      BmAdd(response, "request_id", id);
      BmAdd(response, "kind", kind);
      BmFields data;
      BmFieldsReset(data);
      string error = "";
      bool ok = false;
      if(BmGet(request, "request_id") != id)
         error = "request_id does not match the file name";
      else
         if(kind == BM_REQUEST_CANDLES)
            ok = BmAnswerCandles(request, data, error);
         else
            if(kind == BM_REQUEST_DEALS)
               ok = BmAnswerDeals(request, data, error);
            else
               error = "unknown request kind " + kind;
      BmAdd(response, "status", ok ? "ok" : "error");
      if(!ok)
         BmAdd(response, "error", BmPrintable(error));
      for(int k = 0; k < data.count; k++)
         BmAdd(response, data.keys[k], data.values[k]);
      BmAdd(response, "written_utc", BmUtcText(TimeGMT()));
      if(BmWriteMessage(dir + "\\" + BM_RESPONSES_DIR, names[i], response))
         answered++;
      else
         problem = StringFormat("%s: the response could not be written (error %d)", names[i], GetLastError());
     }
   return(answered);
  }

#endif
//+------------------------------------------------------------------+
