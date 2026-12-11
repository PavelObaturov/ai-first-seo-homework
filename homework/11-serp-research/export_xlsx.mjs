import fs from 'node:fs/promises';
import path from 'node:path';
import {Workbook,SpreadsheetFile} from '@oai/artifact-tool';

const [input,output]=process.argv.slice(2);
if(!input||!output) throw new Error('Usage: export_xlsx.mjs tables.json NEW.xlsx');
try{await fs.access(output);throw new Error('Output exists');}catch(error){if(error.code!=='ENOENT')throw error;}
const data=JSON.parse(await fs.readFile(input,'utf8'));
const wb=Workbook.create();
const summary=wb.worksheets.add('Обзор');
const summaryRows=[['Страница',data.url],['Дата разбора (UTC)',data.created_at],['Источники',data.source_note],
  ['Лист','Состояние данных'],...data.tables.map(table=>[table.name,table.note]),
  ...data.scores.map(row=>[row.engine+' / '+row.category,row.score===null?'Недостаточно данных. Неизвестно '+row.unknown_weight+' из100веса.':row.score])];
summary.getRange('B2').values=[['Исследование поисковой выдачи']];
summary.getRange('B3').values=[['Обзор']];
summary.getRangeByIndexes(4,1,summaryRows.length,2).values=summaryRows;
summary.getRange('C6').values=[[new Date(data.created_at)]];
summary.getRange('C6').setNumberFormat('yyyy-mm-dd hh:mm');
summary.getRangeByIndexes(1,1,summaryRows.length+4,2).format.font={name:'Helvetica Neue',size:10};
summary.getRange('A1:A100').format.columnWidth=2.7;
summary.getRange('B1:B100').format.columnWidth=32;
summary.getRange('C1:C100').format.columnWidth=110;
summary.getRangeByIndexes(4,1,summaryRows.length,2).format.wrapText=true;
summary.getRangeByIndexes(4,1,summaryRows.length,2).format.rowHeight=40;
summary.getRange('B2:C2').format={font:{name:'Helvetica Neue',bold:true,color:'#233B50',size:14},borders:{bottom:{style:'thin',color:'#B8C8D4'}}};
summary.getRange('B3').format.font={name:'Helvetica Neue',size:10,color:'#666666'};
summary.getRange('B5:C5').format.font.bold=true;
summary.getRange('B8:C8').format={fill:'#233B50',font:{name:'Helvetica Neue',bold:true,color:'#FFFFFF',size:10}};
summary.showGridLines=false;
summary.freezePanes.freezeRows(8);

function literal(value){return typeof value==='string'&&value.startsWith('=')?"'"+value:value;}
const evidence=[];
for(const table of data.tables){
  const sheet=wb.worksheets.add(table.name);
  sheet.showGridLines=false;
  const matrix=[table.headers,...table.rows].map(row=>row.map(literal));
  sheet.getRange('B2').values=[[table.name.replaceAll('_',' ')]];
  sheet.getRange('B3').values=[[table.name]];
  sheet.getRange('B5').values=[[table.note]];
  const range=sheet.getRangeByIndexes(6,1,matrix.length,table.headers.length);
  range.values=matrix;
  range.format.font={name:'Helvetica Neue',size:10};
  range.format.verticalAlignment='center';
  range.format.rowHeight=36;
  range.format.wrapText=true;
  sheet.getRangeByIndexes(1,1,1,table.headers.length).format={font:{name:'Helvetica Neue',bold:true,color:'#233B50',size:14},borders:{bottom:{style:'thin',color:'#B8C8D4'}}};
  sheet.getRange('B3').format.font={name:'Helvetica Neue',size:10,color:'#666666'};
  sheet.getRangeByIndexes(4,1,1,table.headers.length).format={font:{name:'Helvetica Neue',italic:true,size:10,color:'#555555'},wrapText:true,rowHeight:36};
  const header=sheet.getRangeByIndexes(6,1,1,table.headers.length);
  header.format={fill:'#233B50',font:{name:'Helvetica Neue',bold:true,color:'#FFFFFF',size:10},wrapText:true,horizontalAlignment:'center',rowHeight:28};
  sheet.getRange('A1:A100').format.columnWidth=2.7;
  for(let column=0;column<table.headers.length;column++){
    const name=table.headers[column];
    let width=['№','n','Частота','Клики','Показы','Позиция','Раз в ТОПе'].includes(name)?14:32;
    if(['URL','URL в выдаче','Тайтл','Недостающие данные'].includes(name))width=58;
    if(['Проверка','Запрос','Источник','Значение'].includes(name))width=42;
    sheet.getRangeByIndexes(1,column+1,Math.max(7,matrix.length+6),1).format.columnWidth=width;
  }
  if(table.name==='Проверки'){
    sheet.getRangeByIndexes(7,6,Math.max(1,table.rows.length),1).setNumberFormat('0.0%');
    sheet.getRangeByIndexes(7,4,Math.max(1,table.rows.length),1).conditionalFormats.add('containsText',{text:'Недостаточно',format:{fill:'#FFF0CA',font:{color:'#775000'}}});
  }
  sheet.freezePanes.freezeRows(7);
  sheet.freezePanes.freezeColumns(2);
  evidence.push({sheet:table.name,rows:table.rows.length,columns:table.headers.length});
}
wb.recalculate();
const errors=await wb.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#NUM!|#SPILL!',options:{useRegex:true,maxResults:20},maxChars:2000});
const previewDir=path.join(path.dirname(output),'previews');
await fs.mkdir(previewDir,{recursive:true});
for(const name of ['Обзор',...data.tables.map(table=>table.name)]){
  const table=data.tables.find(table=>table.name===name);
  const cols=(table?table.headers.length:2)+1;
  const end=String.fromCharCode(64+cols);
  const png=await wb.render({sheetName:name,range:`A1:${end}${name==='Обзор'?14:Math.min(14,Math.max(9,(table?.rows.length||0)+7))}`,scale:1,format:'png'});
  await fs.writeFile(path.join(previewDir,name+'.png'),new Uint8Array(await png.arrayBuffer()));
}
const exported=await SpreadsheetFile.exportXlsx(wb);
await exported.save(output);
await fs.writeFile(path.join(path.dirname(output),'xlsx_authoring_verification.json'),JSON.stringify({sheets:evidence,errorScan:errors.ndjson,renderedSheets:evidence.length+1},null,2));
console.log(JSON.stringify({exported:output,sheets:evidence.length+1,rendered:evidence.length+1}));
