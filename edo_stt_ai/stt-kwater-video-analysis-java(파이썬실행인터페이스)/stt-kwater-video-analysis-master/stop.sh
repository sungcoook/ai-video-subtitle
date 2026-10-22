PROCESS_ID=mecVideoAnls

processid=`ps -ef | grep "mec.pid=${PROCESS_ID}" | grep -v "grep" | awk '{print $2}'`

if [ $processid > 0 ]
then
kill -KILL $processid
echo 'kill..'$processid
else
echo 'Nothing..!'
fi