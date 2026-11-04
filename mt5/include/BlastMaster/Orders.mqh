//+------------------------------------------------------------------+
//| Orders.mqh - las ordenes de blast_master (spec 003, T62; RF-6,    |
//| RF-27, RF-28, RF-53; plan 2.4).                                   |
//|                                                                   |
//| Cada segundo mira instructions\<plan>.txt, en orden de numero de  |
//| plan. Una orden ya marcada (processing\<plan>.txt) no se vuelve a |
//| atender. Una que no se puede leer, o que no pasa una verificacion |
//| (Checks.mqh), no se coloca: queda el evento not_placed con su     |
//| motivo y el archivo se borra. Una que pasa todas se marca         |
//| procesada (se mueve a processing\) antes de cualquier colocacion. |
//|                                                                   |
//| La colocacion esta en Trade.mqh (T63). En la demo sigue apagada   |
//| hasta T76: una orden que pasa todo deja not_placed con el motivo  |
//| placement_disabled.                                               |
//+------------------------------------------------------------------+
#ifndef BLASTMASTER_ORDERS_MQH
#define BLASTMASTER_ORDERS_MQH

#include "Channel.mqh"
#include "Events.mqh"
#include "Checks.mqh"
#include "Trade.mqh"

const string BM_INSTRUCTIONS_DIR = "instructions";

//+------------------------------------------------------------------+
//| No coloca: deja el evento not_placed y borra la orden.            |
//+------------------------------------------------------------------+
void BmRefuse(const string dir, const string name, const long plan, const string reason, const string detail)
  {
   BmFields extra;
   BmFieldsReset(extra);
   BmAdd(extra, "reason", reason);
   if(detail != "")
      BmAdd(extra, "detail", detail);
   BmEmit(dir, "not_placed", plan, "", extra);
   FileDelete(dir + "\\" + BM_INSTRUCTIONS_DIR + "\\" + name, FILE_COMMON);
   PrintFormat("BlastMasterExecutor: plan %I64d not placed: %s%s", plan, reason, detail == "" ? "" : " (" + detail + ")");
  }

//+------------------------------------------------------------------+
//| Atiende las ordenes pendientes. Devuelve cuantas miro.            |
//+------------------------------------------------------------------+
int BmProcessInstructions(const string dir, const long login, const bool tester, const bool attach,
                          const bool only_b)
  {
   string folder = dir + "\\" + BM_INSTRUCTIONS_DIR;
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
   ArraySort(names);
   for(int i = 0; i < found; i++)
     {
      long plan = StringToInteger(StringSubstr(names[i], 0, StringLen(names[i]) - 4));
      if(FileIsExist(dir + "\\" + BM_PROCESSING_DIR + "\\" + names[i], FILE_COMMON))
        {
         BmRefuse(dir, names[i], plan, "already_processed", "the order was marked processed before");
         continue;
        }
      BmFields fields;
      string problem;
      if(!BmReadMessage(folder, names[i], fields, problem))
        {
         if(StringFind(problem, "cannot open") == 0)
            continue;                      // ocupada en este momento: la proxima vuelta
         BmRefuse(dir, names[i], plan, problem == "missing" ? "malformed" : problem, "");
         continue;
        }
      BmOrder order;
      string detail;
      if(!BmParseOrder(fields, order, detail) || order.plan_number != plan)
        {
         BmRefuse(dir, names[i], plan, "malformed", detail == "" ? "plan_number does not match the file name" : detail);
         continue;
        }
      string reason = BmCheckOrder(dir, order, login, tester, detail);
      if(reason != "")
        {
         BmRefuse(dir, names[i], plan, reason, detail);
         continue;
        }
      FolderCreate(dir + "\\" + BM_PROCESSING_DIR, FILE_COMMON);
      if(!FileMove(folder + "\\" + names[i], FILE_COMMON, dir + "\\" + BM_PROCESSING_DIR + "\\" + names[i],
                   FILE_COMMON))
        {
         PrintFormat("BlastMasterExecutor: plan %I64d could not be marked processed (error %d): not placed", plan,
                     GetLastError());
         continue;
        }
      if(!BmTradingAllowed(tester))
        {
         BmFields extra;
         BmFieldsReset(extra);
         BmAdd(extra, "reason", "placement_disabled");
         BmAdd(extra, "detail", "placement on the demo account starts at T76");
         BmEmit(dir, "not_placed", plan, "", extra);
         PrintFormat("BlastMasterExecutor: plan %I64d passed every check (RF-28); placement on the demo account "
                     "starts at T76", plan);
         continue;
        }
      BmPlace(dir, order, attach, only_b);
     }
   return(found);
  }

//+------------------------------------------------------------------+
//| Golden master en el probador (T67, RF-61): las ordenes del        |
//| calendario historico estan en golden\<plan>.txt, cada una con     |
//| send_at_server (la hora del servidor en que se guardo su          |
//| analisis; las escribe tools/golden_master.py). BmGoldenLoad las   |
//| lee al arrancar, despues de vaciar processing, instructions y     |
//| events de la carpeta del probador (una corrida cortada no deja    |
//| marcas). BmGoldenRelease copia cada una a instructions cuando     |
//| llega su hora; desde ahi siguen el camino de siempre. Devuelve    |
//| cuantas solto: en el probador solo entran ordenes asi, y la       |
//| carpeta de ordenes se mira solo en esa vuelta.                    |
//+------------------------------------------------------------------+
const string BM_GOLDEN_DIR = "golden";

string   g_bm_golden_names[];
datetime g_bm_golden_at[];
int      g_bm_golden_count = 0;
int      g_bm_golden_next = 0;

//+------------------------------------------------------------------+
//| Borra los archivos de una carpeta del canal que cumplen pattern.  |
//+------------------------------------------------------------------+
int BmClearFolder(const string folder, const string pattern)
  {
   string name;
   int removed = 0;
   long search = FileFindFirst(folder + "\\" + pattern, name, FILE_COMMON);
   if(search == INVALID_HANDLE)
      return(0);
   do
      if(FileDelete(folder + "\\" + name, FILE_COMMON))
         removed++;
   while(FileFindNext(search, name));
   FileFindClose(search);
   return(removed);
  }

int BmGoldenLoad(const string dir)
  {
   // una corrida empieza limpia aunque otra haya quedado cortada: sin marcas de procesada, ordenes sueltas ni eventos
   BmClearFolder(dir + "\\" + BM_PROCESSING_DIR, "*.txt");
   BmClearFolder(dir + "\\" + BM_INSTRUCTIONS_DIR, "*.txt");
   BmClearFolder(dir + "\\events", "*.log");
   g_bm_golden_count = 0;
   g_bm_golden_next = 0;
   string folder = dir + "\\" + BM_GOLDEN_DIR;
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
   ArraySort(names);                          // numeros de plan del mismo largo: en orden de guardado
   ArrayResize(g_bm_golden_names, found);
   ArrayResize(g_bm_golden_at, found);
   for(int i = 0; i < found; i++)
     {
      BmFields fields;
      string problem;
      datetime at;
      if(!BmReadMessage(folder, names[i], fields, problem) || !BmParseUtc(BmGet(fields, "send_at_server"), at))
        {
         PrintFormat("BlastMasterExecutor: golden order %s skipped: %s", names[i],
                     problem == "" ? "no send_at_server" : problem);
         continue;
        }
      g_bm_golden_names[g_bm_golden_count] = names[i];
      g_bm_golden_at[g_bm_golden_count++] = at;
     }
   return(g_bm_golden_count);
  }

int BmGoldenRelease(const string dir)
  {
   int released = 0;
   while(g_bm_golden_next < g_bm_golden_count && g_bm_golden_at[g_bm_golden_next] <= TimeGMT())
     {
      string name = g_bm_golden_names[g_bm_golden_next++];
      FolderCreate(dir + "\\" + BM_INSTRUCTIONS_DIR, FILE_COMMON);
      if(!FileCopy(dir + "\\" + BM_GOLDEN_DIR + "\\" + name, FILE_COMMON,
                   dir + "\\" + BM_INSTRUCTIONS_DIR + "\\" + name, FILE_COMMON | FILE_REWRITE))
         PrintFormat("BlastMasterExecutor: golden order %s not released (error %d)", name, GetLastError());
      else
         released++;
     }
   return(released);
  }

#endif
//+------------------------------------------------------------------+
