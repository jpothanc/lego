import { redirect } from '@sveltejs/kit';
export const load = ({ params }: { params: { id: string } }) => { throw redirect(308, `/streams/${params.id}`); };
